import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urljoin, urlsplit

from .corpus import HOST, PDF


def explicit_targets(connection, seeds, limit=50, per_seed=8):
    connection.row_factory = sqlite3.Row
    paths = {}
    visited = set()
    seen_sources = set()
    for pid in seeds:
        for target_id, trace in regulation_targets(connection, pid):
            if target_id not in visited:
                visited.add(target_id)
                paths[target_id] = [trace]
                if len(paths) >= limit:
                    return paths
        source = connection.execute("""
            SELECT d.id, d.url, d.links FROM passages p
            JOIN documents d ON d.id=p.document_id WHERE p.id=?
        """, (pid,)).fetchone()
        if source is None or source["id"] in seen_sources:
            continue
        seen_sources.add(source["id"])
        admitted = 0
        for href in dict.fromkeys(json.loads(source["links"])):
            try:
                parsed = urlsplit(urljoin(source["url"], href))
            except ValueError:
                continue
            if parsed.scheme != "https" or parsed.netloc != HOST:
                continue
            canonical = parsed._replace(fragment="").geturl()
            target = connection.execute("""
                SELECT id FROM documents WHERE url=?
                UNION SELECT document_id AS id FROM aliases WHERE url=?
            """, (canonical, canonical)).fetchall()
            if len(target) != 1:
                continue
            doc = target[0]["id"]
            anchor = unquote(parsed.fragment)
            if anchor:
                anchors = connection.execute("""
                    SELECT DISTINCT section_id FROM passages WHERE document_id=? AND anchor=?
                """, (doc, anchor)).fetchall()
                if len(anchors) != 1:
                    continue
                targets = connection.execute("""
                    SELECT id FROM passages WHERE section_id=? ORDER BY start, id LIMIT 1
                """, (anchors[0]["section_id"],)).fetchall()
            elif doc != source["id"]:
                targets = connection.execute("""
                    SELECT id FROM passages WHERE document_id=? ORDER BY start, id LIMIT 1
                """, (doc,)).fetchall()
            else:
                continue
            for found in targets:
                dst = found["id"]
                if dst == pid or dst in visited:
                    continue
                visited.add(dst)
                paths[dst] = [{"type": "html_hyperlink", "source_document": source["id"],
                               "seed_passage": pid, "target_passage": dst,
                               "source_url": source["url"], "href": href,
                               "target_url": parsed.geturl()}]
                admitted += 1
            if len(paths) >= limit:
                return paths
            if admitted >= per_seed:
                break
    return paths

def persist_structure(database, directory):
    counts = Counter()
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        docs = list(db.execute("SELECT id,url,links FROM documents ORDER BY id"))
        by_url = {url: doc for doc, url, _ in docs}
        by_url.update(db.execute("SELECT url,document_id FROM aliases"))
        excluded = {row[0] for row in db.execute("SELECT url FROM audit WHERE reason != 'included'")}
        sections = defaultdict(set)
        for doc, anchor, section in db.execute(
            "SELECT document_id,anchor,section_id FROM passages WHERE anchor IS NOT NULL"
        ):
            sections[(doc, anchor)].add(section)
        with TemporaryDirectory(dir=directory) as staging:
            file = Path(staging) / "structural_edges.jsonl"
            with file.open("w", encoding="utf-8") as output:
                def emit(**edge):
                    output.write(json.dumps(edge) + "\n")
                    counts[edge["type"]] += 1

                for doc, section in db.execute("SELECT DISTINCT document_id,section_id FROM passages"):
                    emit(type="document_section", source=doc, target=section, weight=1)
                previous = None
                for doc, section, passage in db.execute(
                    "SELECT document_id,section_id,id FROM passages ORDER BY document_id,start,id"
                ):
                    emit(type="section_passage", source=section, target=passage, weight=1)
                    if previous and previous[0] == doc:
                        emit(type="adjacent_passage", source=previous[1], target=passage, weight=1)
                    previous = doc, passage
                for doc, url, links in docs:
                    for href in dict.fromkeys(json.loads(links)):
                        try:
                            resolved = urlsplit(urljoin(url, href))
                        except ValueError:
                            emit(type="link_observation", source=doc, source_url=url,
                                 href=href, status="invalid")
                            continue
                        target_url = resolved._replace(fragment="").geturl()
                        if PDF.search(target_url):
                            status = "pdf_reference"
                        elif resolved.scheme != "https" or resolved.netloc != HOST:
                            status = "external"
                        elif target_url in excluded:
                            status = "excluded"
                        elif target_url not in by_url:
                            status = "missing"
                        else:
                            target = by_url[target_url]
                            anchor = unquote(resolved.fragment)
                            matches = sections[(target, anchor)] if anchor else {target}
                            if len(matches) == 1:
                                emit(type="html_hyperlink", source=doc, source_url=url,
                                     href=href, target=next(iter(matches)),
                                     target_url=resolved.geturl(), weight=1)
                                continue
                            status = "ambiguous_anchor" if matches else "missing_anchor"
                        emit(type="link_observation", source=doc, source_url=url, href=href,
                             target_url=resolved.geturl(), status=status)
            file.replace(directory / file.name)
    return dict(counts)


REFERENCE = re.compile(r"\bsection\s+(\d+\.\d+(?:\([a-z0-9]+\))*)\s+of\s+(?:the\s+)?OHS\s+Regulation\b", re.I)


def regulation_targets(connection, pid):
    source = connection.execute("""
        SELECT p.id,p.document_id,p.text,p.start,d.url FROM passages p
        JOIN documents d ON d.id=p.document_id WHERE p.id=?
    """, (pid,)).fetchone()
    if source is None:
        return
    for match in REFERENCE.finditer(source["text"]):
        matches = connection.execute("""
            SELECT p.section_id,min(p.start) AS first,d.url,p.anchor FROM passages p
            JOIN documents d ON d.id=p.document_id
            WHERE p.identifier=? AND d.kind='regulation'
            GROUP BY p.section_id LIMIT 2
        """, (match[1].lower(),)).fetchall()
        if len(matches) != 1:
            continue
        section = matches[0]
        target = connection.execute("""
            SELECT id FROM passages WHERE section_id=? AND start=? ORDER BY id LIMIT 1
        """, (section["section_id"], section["first"])).fetchone()
        if target and target["id"] != pid:
            yield target["id"], {
                "type": "explicit_regulation_reference", "source_url": source["url"],
                "source_passage": pid, "target_passage": target["id"],
                "target_url": section["url"], "observed_text": match[0],
                "source_start": source["start"] + match.start(), "source_end": source["start"] + match.end(),
            }

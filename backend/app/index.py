import json
import re
import sqlite3
from collections import Counter
from hashlib import sha256
from itertools import groupby
from uuid import NAMESPACE_URL, uuid5

from .corpus import identifier


SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE documents (
    id TEXT PRIMARY KEY, url TEXT UNIQUE, title TEXT, file TEXT, raw_hash TEXT,
    cleaned_hash TEXT UNIQUE, kind TEXT, language TEXT, downloaded_at TEXT, normalized TEXT,
    breadcrumbs TEXT, links TEXT
);
CREATE TABLE aliases (
    url TEXT PRIMARY KEY, document_id TEXT REFERENCES documents, file TEXT, raw_hash TEXT,
    anchors TEXT
);
CREATE TABLE passages (
    id TEXT PRIMARY KEY, document_id TEXT REFERENCES documents, section_id TEXT,
    section TEXT, anchor TEXT, identifier TEXT, text TEXT, start INTEGER, end INTEGER
);
CREATE INDEX passage_identifier ON passages(identifier);
CREATE VIRTUAL TABLE lexical USING fts5(title, section, body);
CREATE TABLE audit (url TEXT, file TEXT, reason TEXT);
"""


def chunks(entries, width=320):
    offset = 0
    for _, group in groupby(entries, key=lambda entry: entry[0]):
        lines = list(group)
        key, headings, anchor, _ = lines[0]
        text = "\n".join(entry[3] for entry in lines)
        words = list(re.finditer(r"\S+", text))
        for start in range(0, len(words), width):
            first = words[start].start()
            last = words[min(start + width, len(words)) - 1].end()
            yield key, headings, anchor, text[first:last], offset + first, offset + last
        offset += len(text) + 1


def build(records, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    from tempfile import TemporaryDirectory

    with TemporaryDirectory(dir=destination.parent) as staging:
        from pathlib import Path

        database = Path(staging) / "index.sqlite"
        connection = sqlite3.connect(database)
        try:
            connection.executescript(SCHEMA)
            counts = Counter()
            with connection:
                for record in records:
                    reason = record["reason"]
                    counts[reason] += 1
                    connection.execute("INSERT INTO audit VALUES (?, ?, ?)",
                                       (record["url"], record["file"], reason))
                    if reason == "included":
                        insert_page(connection, record)
                if connection.execute("SELECT count(*) FROM passages").fetchone()[0] == 0:
                    raise ValueError("No eligible passages")
        finally:
            connection.close()
        database.replace(destination)
    return dict(counts)


def insert_page(connection, record):
    page = record["page"]
    entries = page["entries"]
    normalized = "\n".join(entry[3] for entry in entries)
    cleaned_hash = sha256(normalized.encode()).hexdigest()
    row = connection.execute("SELECT id FROM documents WHERE cleaned_hash=?", (cleaned_hash,)).fetchone()
    url = record["url"]
    if row:
        anchors = sorted({entry[2] for entry in entries if entry[2]})
        connection.execute("INSERT INTO aliases VALUES (?, ?, ?, ?, ?)",
                           (url, row[0], record["file"], page["raw_hash"], json.dumps(anchors)))
        return
    doc = uuid5(NAMESPACE_URL, url)
    connection.execute("INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
        str(doc), url, page["title"], record["file"], page["raw_hash"], cleaned_hash, page["type"],
        page["language"], record["downloaded_at"], normalized,
        json.dumps(page["breadcrumbs"]), json.dumps(page["links"])))
    occurrences = Counter()
    for key, headings, anchor, text, start, end in chunks(entries):
        section = uuid5(doc, anchor or json.dumps([headings, key]))
        assert normalized[start:end] == text
        content_hash = sha256(text.encode()).hexdigest()
        occurrences[(section, content_hash)] += 1
        passage = uuid5(section, f"{content_hash}:{occurrences[(section, content_hash)]}")
        heading = headings[-1] if headings else ""
        cursor = connection.execute("INSERT INTO passages VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (
            str(passage), str(doc), str(section), json.dumps(headings), anchor,
            identifier(heading), text, start, end))
        connection.execute("INSERT INTO lexical(rowid, title, section, body) VALUES (?, ?, ?, ?)",
                           (cursor.lastrowid, page["title"], " ".join(headings), text))


def search(connection, query, limit=12, budget=6000, eligible=None, exact_only=False):
    terms = re.findall(r"\w+", query, re.UNICODE)
    connection.row_factory = sqlite3.Row
    fields = """p.*, d.url, d.title, d.file, d.raw_hash, d.kind,
                d.language"""
    join = "FROM passages p JOIN documents d ON d.id=p.document_id"
    if eligible is not None:
        connection.execute("CREATE TEMP TABLE IF NOT EXISTS eligible_passages (id TEXT PRIMARY KEY)")
        connection.execute("DELETE FROM eligible_passages")
        connection.executemany("INSERT INTO eligible_passages VALUES (?)", ((x,) for x in eligible))
        join += " JOIN eligible_passages ep ON ep.id=p.id"
    exact = connection.execute(
        f"""SELECT {fields}, 0.0 AS score {join}
        WHERE (p.identifier IS NOT NULL AND p.identifier=?) OR lower(d.title)=lower(?)
        ORDER BY p.start, p.id LIMIT ?""", (identifier(query), query.strip(), min(4, limit))
    ).fetchall()
    lexical = connection.execute(
        f"""SELECT {fields}, -bm25(lexical, 4.0, 2.0, 1.0) AS score {join}
        JOIN lexical ON lexical.rowid=p.rowid WHERE lexical MATCH ?
        ORDER BY score DESC, p.id LIMIT ?""",
        (" OR ".join(f'"{term}"' for term in terms[:32]), 100)
    ).fetchall() if terms and not exact_only else []
    results = {}
    for rows, reason in ((exact, "exact"), (lexical, "lexical")):
        for row in rows:
            count = len(row["text"].split())
            if row["id"] in results or count > budget or len(results) >= limit:
                continue
            evidence = dict(row)
            evidence["section"] = json.loads(evidence["section"])
            evidence["retrieval_reasons"] = [reason]
            results[row["id"]] = evidence
            budget -= count
    return list(results.values())

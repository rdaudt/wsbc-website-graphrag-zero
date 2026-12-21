"""Explicit, resumable HTML acquisition for the offline WorkSafeBC index."""
import argparse
import hashlib
import json
import os
import sqlite3
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from urllib.error import HTTPError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.robotparser import RobotFileParser

from lxml import etree, html

from .corpus import HOST


ORIGIN = f"https://{HOST}"
AGENT = "WorkSafeBC-HTML-Research-Crawler"
MAX_BYTES = 10 * 1024 * 1024
SEEDS = (
    "/en/law-policy",
    "/en/law-policy/occupational-health-safety/searchable-ohs-regulation",
    "/en/law-policy/occupational-health-safety/searchable-ohs-regulation/ohs-guidelines",
    "/en/law-policy/occupational-health-safety/searchable-ohs-regulation/ohs-policies",
    "/en/law-policy/claims-rehabilitation/compensation-policies",
)
EXCLUDED_EXTENSIONS = {
    ".pdf", ".ashx", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".zip", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".mp4", ".mp3", ".csv", ".xml", ".ics",
}


def scoped_url(value, kind="page"):
    try:
        url = urlsplit(value)
    except ValueError:
        return None
    if url.scheme != "https" or url.netloc != HOST:
        return None
    path = url.path
    if kind == "page":
        from urllib.parse import unquote

        decoded = unquote(path)
        if (not decoded.startswith("/en/") or "\\" in decoded
                or any(part in {".", ".."} for part in decoded.split("/"))
                or decoded.rstrip("/") == "/en/resources/share-a-link"
                or PurePosixPath(decoded.rstrip("/")).suffix.lower() in EXCLUDED_EXTENSIONS):
            return None
    elif kind == "sitemap":
        if not path.lower().endswith(".xml") or url.query:
            return None
    elif path != "/robots.txt" or url.query:
        return None
    return url._replace(fragment="").geturl()


class ScopedRedirect(HTTPRedirectHandler):
    def __init__(self, allowed):
        self.allowed = allowed

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not self.allowed(newurl):
            raise HTTPError(req.full_url, code, "Redirect outside crawl scope", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class SiteClient:
    def __init__(self, contact, delay):
        self.agent = f"{AGENT}/1.0 (contact: {contact})"
        self.delay = delay
        self.last_request = None
        self.robots = None
        try:
            _, _, _, raw = self.fetch(f"{ORIGIN}/robots.txt", "robots")
        except HTTPError as error:
            if error.code not in {404, 410}:
                raise
            raw = b""
        self.robots = RobotFileParser()
        self.robots.parse(raw.decode("utf-8", errors="replace").splitlines())
        self.delay = max(self.delay, self.robots.crawl_delay(AGENT) or 0)
        rate = self.robots.request_rate(AGENT)
        if rate and rate.requests:
            self.delay = max(self.delay, rate.seconds / rate.requests)

    def fetch(self, url, kind):
        def allowed(value):
            return scoped_url(value, kind) and (
                kind == "robots" or self.robots.can_fetch(AGENT, value))

        if not allowed(url):
            raise PermissionError("URL outside scope or disallowed by robots.txt")
        class DelayedRedirect(ScopedRedirect):
            def redirect_request(inner, req, fp, code, msg, headers, newurl):
                redirect = super().redirect_request(req, fp, code, msg, headers, newurl)
                if redirect is not None:
                    self.wait()
                return redirect

        opener = build_opener(DelayedRedirect(allowed))
        self.wait()
        request = Request(url, headers={"User-Agent": self.agent, "Accept": "text/html, application/xml, text/xml"})
        with opener.open(request, timeout=25) as response:
            mime = response.headers.get_content_type()
            if kind == "page" and mime != "text/html":
                return response.url, response.status, mime, None
            data = response.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise ValueError("Response exceeds size limit")
            return response.url, response.status, str(response.headers["Content-Type"] or mime), data

    def wait(self):
        if self.last_request is not None:
            time.sleep(max(0, self.delay - (time.monotonic() - self.last_request)))
        self.last_request = time.monotonic()


def discovery(raw, source, kind):
    if kind == "sitemap":
        tree = etree.fromstring(raw, parser=etree.XMLParser(resolve_entities=False, no_network=True))
        if etree.QName(tree).localname not in {"sitemapindex", "urlset"}:
            raise ValueError("Unexpected sitemap format")
        next_kind = "sitemap" if etree.QName(tree).localname == "sitemapindex" else "page"
        hrefs = tree.xpath("/*/*/*[local-name()='loc']/text()")
    else:
        next_kind = "page"
        tree = html.fromstring(raw, parser=html.HTMLParser(no_network=True))
        hrefs = tree.xpath("//a[@href]/@href")
    for href in hrefs:
        url = scoped_url(urljoin(source, href.strip()), next_kind)
        if url:
            yield url, next_kind


def write_manifest(root, connection):
    temporary = root / "crawl_index.jsonl.tmp"
    with temporary.open("w", encoding="utf-8") as output:
        rows = connection.execute("SELECT manifest FROM saved ORDER BY rowid")
        for (record,) in rows:
            output.write(record + "\n")
    temporary.replace(root / "crawl_index.jsonl")


def crawl(root, client, *, limit, resume=False, recorder=None):
    state = root / "crawl_state.sqlite"
    if resume != state.exists() or (not resume and root.exists() and any(root.iterdir())):
        raise ValueError("Use a new empty output directory or --resume with its existing crawl state")
    raw_dir = root / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(state)) as connection:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS queue (url TEXT PRIMARY KEY, kind TEXT, done INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS saved (url TEXT UNIQUE, manifest TEXT NOT NULL);
        """)
        with connection:
            connection.executemany("INSERT OR IGNORE INTO queue (url,kind) VALUES (?,?)",
                                   [(ORIGIN + path, "page") for path in SEEDS] +
                                   [(ORIGIN + "/sitemap.xml", "sitemap")])
        pages = 0
        try:
            while pages < limit:
                item = connection.execute(
                    "SELECT url,kind FROM queue WHERE done=0 ORDER BY rowid LIMIT 1"
                ).fetchone()
                if not item:
                    break
                url, kind = item
                record, children = None, []
                outcome = "unavailable"
                try:
                    final, status, content_type, raw = client.fetch(url, kind)
                    final = scoped_url(final, kind)
                    outcome = "non_html_or_empty" if kind == "page" else "sitemap"
                    if final and raw and status == 200 and not raw.lstrip().startswith(b"%PDF-"):
                        children = list(discovery(raw, final, kind))
                        if kind == "page":
                            name = hashlib.sha256(final.encode()).hexdigest() + ".html"
                            target = raw_dir / name
                            if not connection.execute("SELECT 1 FROM saved WHERE url=?", (final,)).fetchone():
                                pending = target.with_suffix(".tmp")
                                pending.write_bytes(raw)
                                pending.replace(target)
                                outcome = "saved"
                                record = {"url": final, "file": f"raw/{name}", "status": status,
                                          "content_type": content_type,
                                          "fetched_at": datetime.now(UTC).isoformat(),
                                          "raw_hash": hashlib.sha256(raw).hexdigest()}
                except HTTPError as error:
                    if error.code in {429, 503}:
                        raise
                    outcome = f"http_{error.code}"
                    print(f"Skipped HTTP {error.code} {url}", flush=True)
                except (ValueError, PermissionError, etree.LxmlError) as error:
                    outcome = type(error).__name__
                    print(f"Skipped {url} ({error})", flush=True)
                if recorder:
                    recorder.event("acquisition", outcome, {
                        "request_url": audit_url(url), "final_url": audit_url(record["url"]) if record else None,
                        "kind": kind, "discovered": len(children),
                        "file": record["file"] if record else None,
                        "raw_hash": record["raw_hash"] if record else None,
                    })
                with connection:
                    if record:
                        connection.execute("INSERT INTO saved VALUES (?,?)", (record["url"], json.dumps(record)))
                        pages += 1
                    connection.executemany("INSERT OR IGNORE INTO queue (url,kind) VALUES (?,?)", children)
                    connection.execute("UPDATE queue SET done=1 WHERE url=?", (url,))
        finally:
            write_manifest(root, connection)
        return pages


def audit_url(value):
    parsed = urlsplit(value)
    return parsed._replace(query="", fragment="").geturl()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--limit", type=int, required=True, help="Maximum new HTML pages for this run")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--runs", type=Path, default=Path("data/runs"))
    args = parser.parse_args()
    contact = os.getenv("WSBC_CRAWL_CONTACT", "").strip()
    if (not contact or "@" not in contact or not contact.isascii()
            or any(ord(char) < 33 or ord(char) > 126 for char in contact)):
        parser.error("Set WSBC_CRAWL_CONTACT to a valid crawler contact email")
    if args.limit < 1:
        parser.error("--limit must be positive")
    if args.resume != (args.output / "crawl_state.sqlite").exists() or (
        not args.resume and args.output.exists() and any(args.output.iterdir())
    ):
        parser.error("Use a new empty output directory or --resume with its existing crawl state")
    from .run_manifest import RunRecorder, atomic_json, load_manifest

    marker = args.output / "crawl_lineage.json"
    prior = json.loads(marker.read_bytes()) if args.resume and marker.is_file() else None
    parents = [prior["run_id"]] if prior else []
    for parent in parents:
        load_manifest(args.runs, parent)
    try:
        with RunRecorder(args.runs, "crawl", {
            "scope": ORIGIN + "/en/", "seeds": list(SEEDS), "sitemap": ORIGIN + "/sitemap.xml",
            "limit": args.limit, "resume": args.resume, "minimum_delay_seconds": 1,
        }, parents) as recorder:
            recorder.summary["crawl_id"] = prior["crawl_id"] if prior else recorder.id
            try:
                with recorder.stage("crawl") as detail:
                    count = crawl(args.output, SiteClient(contact, delay=1), limit=args.limit,
                                  resume=args.resume, recorder=recorder)
                    detail.update(saved=count, limit_reached=count == args.limit)
            finally:
                manifest = args.output / "crawl_index.jsonl"
                if manifest.is_file():
                    recorder.freeze("crawl_index", manifest, "crawl_index.jsonl")
                    atomic_json(marker, {"crawl_id": recorder.summary["crawl_id"], "run_id": recorder.id})
            print(f"Crawl run {recorder.id}")
    except KeyboardInterrupt:
        raise SystemExit(130)
    print(f"Saved {count} new HTML pages in {args.output}")


if __name__ == "__main__":
    main()

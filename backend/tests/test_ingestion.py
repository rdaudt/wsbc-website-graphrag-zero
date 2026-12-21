import json
import sqlite3
from contextlib import closing

from app.corpus import audit
from app.index import build, search


def test_offline_audit_and_lexical_provenance(tmp_path):
    root = tmp_path
    raw = root / "raw"
    raw.mkdir()
    cases = {
        "content.html": '<main><nav><p>Unindexed menu</p></nav><h1 id="fall">12.4 Fall protection</h1>'
                        '<p>Inspect the restraint before use.</p><a href="/reference.pdf">PDF reference</a>'
                        '<table><tr><th>Item</th><th>Frequency</th></tr>'
                        '<tr><td>Harness</td><td>Daily</td></tr></table></main>',
        "copy.html": "",
        "pdf.html": "%PDF-1.7",
        "frame.html": '<main><iframe src="/reference.pdf"></iframe></main>',
        "redirect.html": '<meta http-equiv="refresh" content="0;url=/reference.pdf"><main></main>',
        "download.html": '<main><p>Resource description.</p><form method="post">'
                         '<button>Download PDF</button></form></main>',
        "share-a-link.html": '<main><p>Share this page.</p></main>',
        "unlisted.html": "<main><p>Unlisted content.</p></main>",
    }
    cases["copy.html"] = cases["content.html"]
    for file, page in cases.items():
        (raw / file).write_text(page, encoding="utf-8")
    manifest = root / "manifest.jsonl"
    paths = [name for name in cases if name != "unlisted.html"] + ["missing.html", "../outside.html"]
    manifest.write_text("\n".join(json.dumps({
        "file": f"raw/{name}",
        "url": "https://www.worksafebc.com/en/" + name.removesuffix(".html"),
    }) for name in paths), encoding="utf-8")
    rows = list(audit(manifest, root, raw))
    assert [row["reason"] for row in rows] == [
        "included", "included", "pdf", "pdf_wrapper", "pdf_wrapper", "pdf_wrapper",
        "utility", "missing", "unsafe_path", "unlisted",
    ]
    db = root / "index.sqlite"
    build(rows, db)
    with closing(sqlite3.connect(db)) as conn:
        result = search(conn, "12.4")[0]
        assert result["retrieval_reasons"] == ["exact"]
        assert result["anchor"] == "fall"
        assert result["url"].endswith("/content")
        assert "Harness | Daily" in result["text"]
        assert "Unindexed menu" not in result["text"]
        source = conn.execute("SELECT normalized FROM documents").fetchone()[0]
        assert source[result["start"]:result["end"]] == result["text"]
        assert conn.execute("SELECT count(*) FROM aliases").fetchone()[0] == 1
        assert search(conn, "harness")
        assert all(row["url"].endswith("/content") for row in search(conn, "Download PDF"))

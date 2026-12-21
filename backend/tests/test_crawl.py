import json

import pytest

from app.corpus import audit
from app.crawl import ORIGIN, SEEDS, crawl, scoped_url


@pytest.mark.parametrize("path", [
    "/resources/legacy", "/en/resources/example.pdf", "/en/resources/handler.ashx",
    "/en/resources/share-a-link?item=1", "/en/%2e%2e/resources/legacy",
])
def test_crawler_scope_excludes_legacy_route_and_noncontent(path):
    assert scoped_url(ORIGIN + path) is None


def test_resume_writes_manifest_accepted_by_offline_ingestion(tmp_path):
    class Client:
        def __init__(self):
            self.visits = []

        def fetch(self, url, kind):
            self.visits.append(url)
            body = (b'<main><h1>Fixture</h1><p>HTML evidence.</p>'
                    b'<a href="/resources/legacy">Legacy route</a>'
                    b'<a href="/en/resources/example">HTML resource</a></main>')
            return url, 200, "text/html; charset=utf-8", body

    client = Client()
    out = tmp_path / "snapshot"
    assert crawl(out, client, limit=1) == 1
    assert crawl(out, client, limit=1, resume=True) == 1
    with pytest.raises(ValueError):
        crawl(out, client, limit=1)
    manifest = out / "crawl_index.jsonl"
    rows = [json.loads(line) for line in manifest.read_text(encoding="utf-8").splitlines()]
    assert [row["url"] for row in rows] == [ORIGIN + path for path in SEEDS[:2]]
    assert len(client.visits) == 2
    assert all(item["reason"] == "included" for item in audit(manifest, out, out / "raw"))
    assert scoped_url(ORIGIN + "/en/resources/example") is not None

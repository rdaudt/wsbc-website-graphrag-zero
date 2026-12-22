import sqlite3
from contextlib import closing

import numpy as np

from app.corpus import audit
from app.dense import build_dense, dense_search
from app.graph import build_graph
from app.index import build, search


class FixtureEmbeddings:
    fingerprint = "fixture-v1"
    dimension = 3

    def passages(self, texts):
        return np.array([[1, .1, .1] if "Harness" in t else
                         [.1, 1, .1] if "Radiation" in t else [.1, .1, 1]
                         for t in texts], dtype=np.float32)

    def query(self, text):
        return self.passages([text])


def test_real_indexes_with_deterministic_fixture_vectors(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    pages = {
        "harness": '<main><h1 id="harness">Harness</h1><p>Inspect the equipment.'
                   ' <a href="/radiation#light">Related section</a></p></main>',
        "radiation": '<main><h1 id="light">Radiation</h1><p>Optical exposures.</p></main>',
        "other": '<main><h1>Noise</h1><p>Hearing protection.</p></main>',
    }
    import json

    lines = []
    for name, markup in pages.items():
        (raw / f"{name}.html").write_text(markup, encoding="utf-8")
        lines.append(json.dumps({"url": f"https://www.worksafebc.com/{name}",
                                 "file": f"raw/{name}.html"}))
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text("\n".join(lines), encoding="utf-8")
    db, target, cache = (tmp_path / name for name in ("index.sqlite", "dense", "cache.sqlite"))
    build(audit(manifest, tmp_path, raw), db)
    provider = FixtureEmbeddings()
    assert build_dense(db, target, cache, provider)["cache_hits"] == 0
    assert build_dense(db, target, cache, provider)["cache_hits"] == 3
    graph = build_graph(db, target)
    assert graph["isolates"] == 3
    assert graph["topics"] == 4
    with closing(sqlite3.connect(db)) as connection:
        assert search(connection, "Harness")[0]["title"] == "Harness"
        for mode in ("vector", "hybrid", "zero", "zero_structure"):
            rows = dense_search(db, connection, target, provider, "Harness", mode, 3)
            assert rows[0]["retrieval_reasons"][0] == "exact"
            assert len({row["id"] for row in rows}) == len(rows)
        assert any(row["url"].endswith("/radiation") for row in rows)
        only_noise = {row[0] for row in connection.execute(
            "SELECT p.id FROM passages p JOIN documents d ON d.id=p.document_id WHERE d.title='Noise'"
        )}
        filtered = dense_search(db, connection, target, provider, "Noise", "zero_structure", 3,
                                eligible=only_noise)
        assert [row["title"] for row in filtered] == ["Noise"]
        from app.api import retrieval_graph

        trace = {"seeds": [], "memberships": {}, "paths": [], "communities": []}
        traced = dense_search(db, connection, target, provider, "Harness", "zero_structure", 3, trace=trace)
        assert traced == rows
        preview = retrieval_graph(connection, trace, traced)
        node_ids = {node["id"] for node in preview["nodes"]}
        assert preview["communities"]
        assert any(edge["type"] == "html_hyperlink" for edge in preview["edges"])
        assert all({edge["source"], edge["target"]} <= node_ids for edge in preview["edges"])
        assert [item["id"] for item in preview["context"]] == [row["id"] for row in traced]
        assert any(path["href"] == "/radiation#light"
                   for row in rows for path in row["graph_paths"])


def test_refresh_keeps_active_database_on_failed_build(tmp_path, monkeypatch):
    from app import refresh

    path = tmp_path / "active.sqlite"
    path.write_bytes(b"active snapshot")
    def fail(*args, **kwargs):
        raise ValueError("invalid staged data")
    monkeypatch.setattr(refresh, "build_dense", fail)
    monkeypatch.setattr(refresh, "LocalEmbeddings", lambda: None)

    def source():
        import json
        raw = tmp_path / "raw"
        raw.mkdir()
        (raw / "page.html").write_text("<main><h1>Page</h1><p>Fixture.</p></main>", encoding="utf-8")
        mapping = tmp_path / "mapping.jsonl"
        mapping.write_text(json.dumps({"url": "https://www.worksafebc.com/en/fixture",
                                       "file": "raw/page.html"}), encoding="utf-8")
        return audit(mapping, tmp_path, raw)

    import pytest

    with pytest.raises(ValueError, match="invalid staged data"):
        refresh.refresh(source(), path, tmp_path / "vectors", tmp_path / "cache.sqlite")
    assert path.read_bytes() == b"active snapshot"


def test_communities_expand_coverage_under_shared_budget(tmp_path):
    import json

    class BroadEmbeddings:
        fingerprint = "broad-fixture-v1"
        dimension = 2

        def passages(self, texts):
            return np.array([[1., 0.] if "Harness" in t else [0., 1.] for t in texts],
                            dtype=np.float32)

        def query(self, _):
            return np.array([[1., .7]], dtype=np.float32)

    raw = tmp_path / "raw"
    raw.mkdir()
    manifest = tmp_path / "manifest.jsonl"
    records = []
    for theme in ("Harness", "Radiation"):
        for i in range(3):
            name = f"{theme}-{i}"
            markup = f"<main><h1>{theme} resource {i}</h1><p>Test evidence {name}.</p></main>"
            (raw / f"{name}.html").write_text(markup, encoding="utf-8")
            records.append(json.dumps({"url": f"https://www.worksafebc.com/en/{name}",
                                       "file": f"raw/{name}.html"}))
    manifest.write_text("\n".join(records), encoding="utf-8")
    db, vectors, cache = (tmp_path / stem for stem in ("index.sqlite", "vectors", "cache.sqlite"))
    provider = BroadEmbeddings()
    build(audit(manifest, tmp_path, raw), db)
    build_dense(db, vectors, cache, provider)
    summary = build_graph(db, vectors)
    assert summary["components"] == 2
    with closing(sqlite3.connect(db)) as connection:
        hybrid = dense_search(db, connection, vectors, provider, "overview", "hybrid", 2)
        topic = dense_search(db, connection, vectors, provider, "overview", "zero", 2)
    assert all("Harness" in item["title"] for item in hybrid)
    assert len({item["title"].split()[0] for item in topic}) == 2


def test_explicit_regulation_reference_requires_unique_target(tmp_path):
    import json

    from app.structure import explicit_targets

    raw = tmp_path / "raw"
    raw.mkdir()
    source = "https://www.worksafebc.com/en/guidance"
    regulation = "https://www.worksafebc.com/en/ohs-regulation/part-12"
    (raw / "source.html").write_text(
        "<main><h1>Guidance</h1><p>See section 12.4 of the OHS Regulation.</p></main>",
        encoding="utf-8",
    )
    (raw / "target.html").write_text(
        '<main><h2 id="section-12-4">12.4 Equipment</h2><p>Fixture equipment text.</p></main>',
        encoding="utf-8",
    )
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text("\n".join(json.dumps({"url": url, "file": name}) for url, name in
                                  [(source, "raw/source.html"), (regulation, "raw/target.html")]),
                        encoding="utf-8")
    database = tmp_path / "index.sqlite"
    build(audit(manifest, tmp_path, raw), database)
    with closing(sqlite3.connect(database)) as db:
        pid = db.execute(
            "SELECT p.id FROM passages p JOIN documents d ON d.id=p.document_id WHERE d.url=?",
            (source,),
        ).fetchone()[0]
        path = next(iter(explicit_targets(db, [pid]).values()))[0]
        assert path["type"] == "explicit_regulation_reference"
        assert path["observed_text"] == "section 12.4 of the OHS Regulation"
        assert path["target_url"] == regulation

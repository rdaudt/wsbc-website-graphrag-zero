import json
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path

import pytest
from fastapi import HTTPException

from app import api
from app.index import build
from app.releases import SearchRelease


@pytest.fixture
def graph_release(tmp_path):
    database = tmp_path / "lexical.sqlite"
    record = {"reason": "included", "url": "https://www.worksafebc.com/en/guide",
              "file": "guide.html", "downloaded_at": "2026-01-01", "page": {
                  "title": "Harness guide", "type": "guide", "language": "en", "raw_hash": "fixture",
                  "breadcrumbs": [], "links": [],
                  "entries": [("main", ["Harness use"], "harness", "Use a harness for fall protection.")],
              }}
    build([record], database)
    with closing(sqlite3.connect(database)) as db:
        passage_id = db.execute("SELECT id FROM passages").fetchone()[0]
    (tmp_path / "graph_map.json").write_text(json.dumps({
        "snapshot_id": sha256(database.read_bytes()).hexdigest(),
        "nodes": [{"id": passage_id, "label": "Harness use", "node_type": "passage",
                   "community_id": "community-a", "community_label": "Fall protection", "x": 1.0, "y": 2.0}],
        "edges": [],
        "communities": [{"id": "community-a", "label": "Fall protection", "size": 1,
                         "parent_id": None, "depth": 0}],
    }), encoding="utf-8")
    token = api.bound_release.set(SearchRelease(database, tmp_path, "release-test"))
    try:
        yield passage_id
    finally:
        api.bound_release.reset(token)


def test_full_graph_map_search_and_node_details(graph_release):
    passage_id = graph_release
    response = api.full_graph_map()
    graph = json.loads(Path(response.path).read_text(encoding="utf-8"))
    assert response.headers["x-graph-release"] == "release-test"
    assert response.headers["x-graph-snapshot"] == sha256(Path(response.path).parent.joinpath("lexical.sqlite").read_bytes()).hexdigest()
    assert len(graph["nodes"]) == 1 and len(graph["edges"]) == 0
    hits = api.search_graph_nodes("Harness")
    assert hits["results"][0]["id"] == passage_id
    assert hits["results"][0]["community_label"] == "Fall protection"
    detail = api.full_graph_node(passage_id)
    assert detail["title"] == "Harness guide"
    assert detail["anchor"] == "harness"


def test_graph_search_validates_query_and_community(graph_release):
    with pytest.raises(HTTPException) as empty:
        api.search_graph_nodes(" ")
    assert empty.value.status_code == 422
    with pytest.raises(HTTPException) as long:
        api.search_graph_nodes("x" * 201)
    assert long.value.status_code == 422
    with pytest.raises(HTTPException) as missing:
        api.search_graph_nodes("Harness", community_id="missing")
    assert missing.value.status_code == 404


def test_full_graph_node_rejects_unknown_id(graph_release):
    with pytest.raises(HTTPException) as missing:
        api.full_graph_node("not-a-passage")
    assert missing.value.status_code == 404


def test_graph_search_and_details_reject_a_stale_release(graph_release):
    with pytest.raises(HTTPException) as search:
        api.search_graph_nodes("Harness", release_id="older-release")
    assert search.value.status_code == 409
    with pytest.raises(HTTPException) as detail:
        api.full_graph_node(graph_release, release_id="older-release")
    assert detail.value.status_code == 409


def test_graph_search_and_details_reject_a_different_snapshot(graph_release):
    with pytest.raises(HTTPException) as search:
        api.search_graph_nodes("Harness", snapshot_id="other-snapshot")
    assert search.value.status_code == 409
    with pytest.raises(HTTPException) as detail:
        api.full_graph_node(graph_release, snapshot_id="other-snapshot")
    assert detail.value.status_code == 409
    snapshot = api.full_graph_map().headers["X-Graph-Snapshot"]
    assert api.full_graph_node(graph_release, snapshot_id=snapshot)["id"] == graph_release

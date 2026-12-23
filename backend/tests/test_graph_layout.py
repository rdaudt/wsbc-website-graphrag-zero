import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from app.graph_layout import graph_fingerprint, validate_graph_map, write_graph_map_input


def source_artifacts(tmp_path):
    database = tmp_path / "index.sqlite"
    vectors = tmp_path / "dense"
    vectors.mkdir()
    import sqlite3

    with sqlite3.connect(database) as db:
        db.executescript("""
            CREATE TABLE documents (id TEXT, title TEXT, url TEXT);
            CREATE TABLE passages (id TEXT, section TEXT, anchor TEXT, title TEXT,
              document_id TEXT, section_id TEXT, start INTEGER);
        """)
        db.executemany("INSERT INTO documents VALUES (?,?,?)", [
            ("doc-a", "Harness", "https://example.test/a"),
            ("doc-b", "Safety", "https://example.test/b"),
        ])
        db.executemany("INSERT INTO passages VALUES (?,?,?,?,?,?,?)", [
            ("p1", '["Harness"]', "one", None, "doc-a", "section-a", 0),
            ("p2", '["Safety"]', "two", None, "doc-b", "section-b", 0),
        ])
    (vectors / "topics.json").write_text(json.dumps({"topics": [
        {"id": "root", "parent_id": None, "depth": 0, "label": "All", "size": 2, "leaf": False, "members": []},
        {"id": "c1", "parent_id": "root", "depth": 1, "label": "Harness", "size": 1, "leaf": True, "members": ["p1"]},
        {"id": "c2", "parent_id": "root", "depth": 1, "label": "Safety", "size": 1, "leaf": True, "members": ["p2"]},
    ]}), encoding="utf-8")
    (vectors / "semantic_edges.jsonl").write_text(json.dumps({
        "source": "p1", "target": "p2", "type": "semantic_similarity", "weight": 0.7,
    }) + "\n", encoding="utf-8")
    (vectors / "structural_edges.jsonl").write_text("\n".join(json.dumps(edge) for edge in [
        {"source": "p1", "target": "p2", "type": "adjacent_passage", "weight": 1},
        {"source": "doc-a", "target": "doc-b", "type": "html_hyperlink", "weight": 1},
        {"source": "doc-a", "target": "doc-b", "type": "link_observation"},
    ]) + "\n", encoding="utf-8")
    return database, vectors


def test_graph_map_input_maps_passages_and_renderable_relationships(tmp_path):
    database, vectors = source_artifacts(tmp_path)
    target = tmp_path / "graph_map.input.json"
    counts = write_graph_map_input(database, vectors, target)
    graph = json.loads(target.read_text(encoding="utf-8"))
    assert counts == {"nodes": 2, "edges": 3, "communities": 3}
    assert {node["id"]: node["community_id"] for node in graph["nodes"]} == {"p1": "c1", "p2": "c2"}
    assert {edge["type"] for edge in graph["edges"]} == {
        "semantic_similarity", "adjacent_passage", "html_hyperlink",
    }
    assert all(edge["source"] in {"p1", "p2"} and edge["target"] in {"p1", "p2"}
               for edge in graph["edges"])


def test_graph_fingerprint_changes_when_source_graph_changes(tmp_path):
    for name, contents in (("topics.json", b"topics"), ("semantic_edges.jsonl", b"semantic"),
                           ("structural_edges.jsonl", b"structural")):
        (tmp_path / name).write_bytes(contents)
    before = graph_fingerprint(tmp_path)
    (tmp_path / "semantic_edges.jsonl").write_bytes(b"changed semantic")
    assert graph_fingerprint(tmp_path) != before


def test_layout_script_adds_finite_coordinates_and_validates_map(tmp_path):
    pytest.importorskip("numpy")
    database, vectors = source_artifacts(tmp_path)
    source = tmp_path / "input.json"
    output = tmp_path / "graph_map.json"
    repeat = tmp_path / "graph_map.repeat.json"
    write_graph_map_input(database, vectors, source)
    frontend = Path(__file__).resolve().parents[2] / "frontend"
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm or not (frontend / "node_modules/.bin/tsx").exists() and os.name != "nt":
        pytest.skip("Install the pinned frontend dependencies to run the layout script")
    subprocess.run([npm, "exec", "--", "tsx", "scripts/precompute-layout.ts", str(source), str(output)],
                   cwd=frontend, check=True)
    subprocess.run([npm, "exec", "--", "tsx", "scripts/precompute-layout.ts", str(source), str(repeat)],
                   cwd=frontend, check=True)
    summary = validate_graph_map(output, {"p1", "p2"})
    assert summary["nodes"] == 2
    graph = json.loads(output.read_text(encoding="utf-8"))
    assert all(isinstance(node["x"], (int, float)) and isinstance(node["y"], (int, float))
               for node in graph["nodes"])
    repeated = json.loads(repeat.read_text(encoding="utf-8"))
    assert [(node["x"], node["y"]) for node in graph["nodes"]] == [
        (node["x"], node["y"]) for node in repeated["nodes"]
    ]


@pytest.mark.parametrize("mutate", [
    lambda graph: graph["nodes"].append(graph["nodes"][0]),
    lambda graph: graph["edges"].append({"source": "p1", "target": "missing", "type": "adjacent_passage", "weight": 1}),
    lambda graph: graph["nodes"][0].update({"x": float("nan")}),
    lambda graph: graph["nodes"][0].update({"community_id": "missing"}),
])
def test_graph_map_validator_rejects_broken_data(tmp_path, mutate):
    graph = {"nodes": [
        {"id": "p1", "label": "One", "node_type": "passage", "community_id": "c1", "x": 1, "y": 2},
        {"id": "p2", "label": "Two", "node_type": "passage", "community_id": "c1", "x": 2, "y": 3},
    ], "edges": [], "communities": [{"id": "c1", "label": "Community"}]}
    mutate(graph)
    target = tmp_path / "graph.json"
    target.write_text(json.dumps(graph), encoding="utf-8")
    with pytest.raises(ValueError):
        validate_graph_map(target, {"p1", "p2"})

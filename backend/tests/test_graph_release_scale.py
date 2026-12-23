"""Release-scale acceptance checks; skipped when no built release is present."""
import json
import math
import os
import shutil
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

import pytest

from app.graph_layout import validate_graph_map, write_graph_map_input

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOTS = ROOT / "data" / "snapshots"
TOLERANCE = 0.05


def active_release():
    pointer = SNAPSHOTS / "active.json"
    if not pointer.is_file():
        pytest.skip("No active release is present")
    release = SNAPSHOTS / "releases" / json.loads(pointer.read_text())["release_id"]
    vectors = next(iter(sorted((release / "dense").glob("*/topics.json"))), None)
    if not (release / "graph_map.json").is_file() or vectors is None:
        pytest.skip("Active release has no graph map")
    return release, vectors.parent


def line_count(path):
    with path.open(encoding="utf-8") as stream:
        return sum(1 for line in stream if line.strip())


def test_release_graph_map_reconciles_with_source_artifacts():
    release, vectors = active_release()
    database = release / "lexical.sqlite"
    with closing(sqlite3.connect(database)) as db:
        passages = {row[0] for row in db.execute("SELECT id FROM passages")}
    saved = validate_graph_map(release / "graph_map.json", passages)
    assert saved["nodes"] == len(passages)
    assert saved["edge_types"]["semantic_similarity"] == line_count(vectors / "semantic_edges.jsonl")
    assert sum(saved["edge_types"].values()) == saved["edges"]
    assert saved["edge_types"].get("adjacent_passage", 0) > 0
    with closing(sqlite3.connect(database)) as db:
        assert saved["communities"] == len(json.loads((vectors / "topics.json").read_text())["topics"])


def test_repeated_layout_builds_match_within_tolerance(tmp_path):
    release, vectors = active_release()
    database = release / "lexical.sqlite"
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm:
        pytest.skip("npm is required")
    source = tmp_path / "input.json"
    counts = write_graph_map_input(database, vectors, source)
    outputs = []
    for run in range(2):
        target = tmp_path / f"layout-{run}.json"
        subprocess.run([npm, "exec", "--", "tsx", str(ROOT / "frontend/scripts/precompute-layout.ts"),
                        str(source), str(target)], cwd=ROOT / "frontend", check=True)
        outputs.append({node["id"]: (node["x"], node["y"])
                        for node in json.loads(target.read_text())["nodes"]})
    shipped = {node["id"]: (node["x"], node["y"])
               for node in json.loads((release / "graph_map.json").read_text())["nodes"]}
    assert len(outputs[0]) == counts["nodes"] == len(shipped)
    for other in (outputs[1], shipped):
        worst = max(max(abs(a - c), abs(b - d))
                    for key, (a, b) in outputs[0].items() for c, d in [other[key]])
        assert math.isfinite(worst) and worst <= TOLERANCE, worst

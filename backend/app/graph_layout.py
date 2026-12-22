"""Build and validate the passage-level graph map for a search release."""

import json
import math
import os
import shutil
import sqlite3
import subprocess
import tempfile
from functools import lru_cache
from collections import Counter
from contextlib import closing
from pathlib import Path
from hashlib import sha256


def graph_fingerprint(vector_directory: Path) -> str:
    paths = [vector_directory / name for name in
             ("topics.json", "semantic_edges.jsonl", "structural_edges.jsonl")]
    stamps = tuple((path.name, path.stat().st_size, path.stat().st_mtime_ns) for path in paths)
    return _graph_fingerprint(str(vector_directory), stamps)


@lru_cache(maxsize=16)
def _graph_fingerprint(directory: str, stamps: tuple) -> str:
    digest = sha256()
    for name, _, _ in stamps:
        digest.update(name.encode("utf-8") + b"\0")
        with (Path(directory) / name).open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    return digest.hexdigest()


def write_graph_map_input(database: Path, vector_directory: Path, output: Path) -> dict:
    """Write deterministic passage nodes and renderable semantic/structural edges."""
    topics = json.loads((vector_directory / "topics.json").read_text(encoding="utf-8"))["topics"]
    membership = {}
    community_labels = {}
    for topic in topics:
        if topic["leaf"]:
            for passage_id in topic["members"]:
                if passage_id in membership:
                    raise ValueError(f"Passage belongs to multiple leaf communities: {passage_id}")
                membership[passage_id] = topic["id"]
                community_labels[topic["id"]] = topic["label"]

    with closing(sqlite3.connect(database)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("""
            SELECT p.id, p.section, p.anchor, d.title, d.url
            FROM passages p JOIN documents d ON d.id=p.document_id ORDER BY p.id
        """).fetchall()
        first_by_document = {}
        first_by_section = {}
        for row in db.execute("""
            SELECT id, document_id, section_id FROM passages ORDER BY document_id, start, id
        """):
            first_by_document.setdefault(row[1], row[0])
            first_by_section.setdefault(row[2], row[0])
        docs = {row[0]: first_by_document[row[0]] for row in db.execute("SELECT id FROM documents")
                if row[0] in first_by_document}

    known = {row["id"] for row in rows}
    if set(membership) != known:
        raise ValueError("Leaf topic membership does not cover every passage exactly once")
    nodes = []
    for row in rows:
        section = json.loads(row["section"])
        label = (section[-1] if section else row["title"]) or row["title"] or row["url"]
        nodes.append({"id": row["id"], "label": label[:100], "node_type": "passage",
                      "community_id": membership[row["id"]],
                      "community_label": community_labels[membership[row["id"]]]})

    edges = []
    edge_keys = set()
    semantic_file = vector_directory / "semantic_edges.jsonl"
    with semantic_file.open(encoding="utf-8") as stream:
        for line in stream:
            edge = json.loads(line)
            if edge["source"] not in known or edge["target"] not in known:
                raise ValueError("Semantic graph contains an unknown passage endpoint")
            edges.append({"source": edge["source"], "target": edge["target"],
                          "type": edge["type"], "weight": float(edge["weight"])})
            edge_keys.add((edge["source"], edge["target"], edge["type"]))

    structural_file = vector_directory / "structural_edges.jsonl"
    with structural_file.open(encoding="utf-8") as stream:
        for line in stream:
            edge = json.loads(line)
            edge_type = edge["type"]
            if edge_type == "adjacent_passage":
                source, target = edge["source"], edge["target"]
            elif edge_type == "html_hyperlink":
                source = (first_by_section.get(edge["source"]) or docs.get(edge["source"]))
                target = (first_by_section.get(edge["target"]) or docs.get(edge["target"]))
            else:
                continue
            if source not in known or target not in known or source == target:
                continue
            key = (source, target, edge_type)
            if key in edge_keys:
                continue
            edge_keys.add(key)
            edges.append({"source": source, "target": target, "type": edge_type,
                          "weight": float(edge.get("weight", 1.0))})

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({"nodes": nodes, "edges": edges,
                                  "snapshot_id": sha256(database.read_bytes()).hexdigest(),
                                  "graph_fingerprint": graph_fingerprint(vector_directory),
                                  "communities": [{"id": topic["id"], "label": topic["label"],
                                                   "size": topic["size"], "parent_id": topic["parent_id"],
                                                   "depth": topic["depth"]}
                                                  for topic in topics]},
                                 separators=(",", ":")), encoding="utf-8")
    return {"nodes": len(nodes), "edges": len(edges), "communities": len(topics)}


def compute_graph_map(database: Path, vector_directory: Path, output: Path) -> dict:
    """Run the pinned local layout script and validate its output."""
    root = Path(__file__).resolve().parents[2]
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    frontend = root / "frontend"
    script = frontend / "scripts" / "precompute-layout.ts"
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm or not script.is_file():
        raise RuntimeError("Node.js, npm, and frontend dependencies are required to compute the graph map")
    with tempfile.TemporaryDirectory() as temporary:
        source = Path(temporary) / "graph_map.input.json"
        counts = write_graph_map_input(database, vector_directory, source)
        subprocess.run([npm, "exec", "--", "tsx", str(script), str(source), str(output)],
                       cwd=frontend, check=True)
    with closing(sqlite3.connect(database)) as db:
        known = {row[0] for row in db.execute("SELECT id FROM passages")}
    return {"input": counts, "layout": validate_graph_map(output, known)}


def validate_graph_map(path: Path, known_passage_ids: set[str]) -> dict:
    graph = json.loads(path.read_text(encoding="utf-8"))
    nodes, edges, communities = graph.get("nodes"), graph.get("edges"), graph.get("communities")
    if not isinstance(nodes, list) or not isinstance(edges, list) or not isinstance(communities, list):
        raise ValueError("Graph map must contain node, edge, and community arrays")
    ids = [node.get("id") for node in nodes]
    if len(ids) != len(set(ids)) or set(ids) != known_passage_ids:
        raise ValueError("Graph map passage IDs do not match the database")
    community_ids = {community.get("id") for community in communities}
    for node in nodes:
        if (node.get("node_type") != "passage" or node.get("community_id") not in community_ids
                or not isinstance(node.get("label"), str)):
            raise ValueError("Graph map node has invalid type, label, or community")
        if (not isinstance(node.get("x"), (int, float)) or not math.isfinite(node["x"])
                or not isinstance(node.get("y"), (int, float)) or not math.isfinite(node["y"])):
            raise ValueError("Graph map node has missing or non-finite coordinates")
    allowed = {"semantic_similarity", "adjacent_passage", "html_hyperlink"}
    for edge in edges:
        if (edge.get("source") not in known_passage_ids or edge.get("target") not in known_passage_ids
                or edge.get("type") not in allowed):
            raise ValueError("Graph map edge has an unknown endpoint or relationship type")
        if not isinstance(edge.get("weight"), (int, float)) or not math.isfinite(edge["weight"]):
            raise ValueError("Graph map edge has an invalid weight")
    return {"nodes": len(nodes), "edges": len(edges), "communities": len(communities),
            "bytes": path.stat().st_size, "edge_types": dict(Counter(edge["type"] for edge in edges))}

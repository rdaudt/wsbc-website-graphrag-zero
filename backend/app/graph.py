import json
import sqlite3
from collections import Counter
from contextlib import closing
from functools import lru_cache
from hashlib import sha256
from math import log
from pathlib import Path
from tempfile import TemporaryDirectory

import faiss
import igraph
import leidenalg
import numpy as np


def edges_for(index, vectors, k=15, threshold=0.45):
    edges = {}
    for start in range(0, len(vectors), 128):
        scores, destinations = index.search(vectors[start:start + 128], min(k + 1, len(vectors)))
        for offset, (weights, targets) in enumerate(zip(scores, destinations, strict=True)):
            source = start + offset
            admitted = [(float(weight), int(target)) for weight, target in
                        zip(weights, targets, strict=True)
                        if target >= 0 and target != source and weight >= threshold]
            for weight, target in admitted[:k]:
                edge = tuple(sorted((source, target)))
                edges[edge] = max(weight, edges.get(edge, -1))
    return edges


def partition(graph, seed, resolution):
    if not graph.ecount():
        return [[row] for row in graph.vs["row"]]
    groups = leidenalg.find_partition(graph, leidenalg.RBConfigurationVertexPartition,
                                      weights="weight", seed=seed, resolution_parameter=resolution)
    return sorted(sorted(graph.vs[group]["row"]) for group in groups)


def hierarchy(graph, vectors, ids, headings, depth_limit=3, min_split=40,
              seed=42, resolution=1.0):
    token_counts = [Counter(word for word in heading.lower().split() if word.isalpha()
                            and len(word) > 3 and word not in {"worksafebc", "section", "with", "from"})
                    for heading in headings]
    frequency = Counter(word for counts in token_counts for word in counts)
    topics = []

    def visit(rows, parent, depth):
        topic_id = sha256((f"leiden:{seed}:{resolution}:" + "|".join(ids[row] for row in rows)).encode()).hexdigest()[:24]
        centroid = vectors[rows].mean(axis=0)
        norm = np.linalg.norm(centroid)
        centroid = centroid / norm if norm > 1e-8 else vectors[rows[0]]
        scores = vectors[rows] @ centroid
        ranked = sorted(zip(rows, scores, strict=True), key=lambda pair: (-pair[1], pair[0]))
        terms = Counter()
        for row in rows:
            terms.update(token_counts[row])
        best = sorted(terms, key=lambda word: (
            -terms[word] * log(1 + len(ids) / (1 + frequency[word])), word))[:3]
        topic = {
            "id": topic_id, "parent_id": parent, "depth": depth, "size": len(rows),
            "label": "All content" if depth == 0 else " / ".join(best) or "Unlabelled",
            "cohesion": float(scores.mean()), "members": [ids[row] for row in rows],
            "representatives": [ids[row] for row, _ in ranked[:5]], "leaf": True,
        }
        topics.append((topic, centroid))
        if depth >= depth_limit or (depth and len(rows) < min_split):
            return
        groups = partition(graph.induced_subgraph(rows), seed, resolution)
        if len(groups) > 1:
            topic["leaf"] = False
            for group in groups:
                visit(group, topic_id, depth + 1)

    if ids:
        visit(list(range(len(ids))), None, 0)
    return topics


def build_graph(database, target, *, k=15, threshold=0.45, seed=42, resolution=1.0,
                max_depth=3, min_split=40):
    if not 1 <= k <= 100 or not 0 <= threshold <= 1:
        raise ValueError("Use k from 1 to 100 and a cosine threshold from 0 to 1")
    if not 0 <= seed <= 2**31 - 1 or not 0 < resolution <= 10:
        raise ValueError("Use a nonnegative seed and resolution in (0, 10]")
    if not 1 <= max_depth <= 8 or min_split < 2:
        raise ValueError("Use a max depth from 1 to 8 and a minimum split size of at least 2")
    directory = target / sha256(database.read_bytes()).hexdigest()
    vectors = np.load(directory / "vectors.npy", allow_pickle=False)
    ids = [json.loads(line) for line in (directory / "vector_ids.jsonl").read_text(encoding="utf-8").splitlines()]
    index = faiss.read_index(str(directory / "passages.faiss"))
    if len(ids) != len(vectors) or len(ids) != index.ntotal:
        raise ValueError("Dense snapshot row mapping mismatch")
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        headings = dict(connection.execute("""
            SELECT p.id, d.title || ' ' || p.section FROM passages p
            JOIN documents d ON d.id=p.document_id
        """))
    weights = edges_for(index, vectors, k=k, threshold=threshold)
    graph = igraph.Graph(n=len(ids), edges=list(weights))
    graph.vs["row"] = list(range(len(ids)))
    graph.es["weight"] = list(weights.values())
    topics = hierarchy(graph, vectors, ids, [headings[pid] for pid in ids],
                       depth_limit=max_depth, min_split=min_split, seed=seed, resolution=resolution)
    stats = {"nodes": len(ids), "edges": len(weights), "isolates": graph.degree().count(0),
             "components": len(graph.connected_components()), "k": k, "threshold": threshold,
             "seed": seed, "resolution": resolution, "max_depth": max_depth, "min_split": min_split}
    with TemporaryDirectory(dir=directory) as staging:
        stage = Path(staging)
        with (stage / "semantic_edges.jsonl").open("w", encoding="utf-8") as stream:
            for (left, right), weight in sorted(weights.items()):
                stream.write(json.dumps({"source": ids[left], "target": ids[right],
                                         "type": "semantic_similarity", "weight": weight}) + "\n")
        np.save(stage / "topic_vectors.npy", np.asarray([v for _, v in topics]), allow_pickle=False)
        (stage / "topics.json").write_text(json.dumps({
            "semantic": stats, "topics": [topic for topic, _ in topics],
        }), encoding="utf-8")
        for file in ("semantic_edges.jsonl", "topic_vectors.npy", "topics.json"):
            (stage / file).replace(directory / file)
    from .structure import persist_structure

    structure = persist_structure(database, directory)
    return stats | {"topics": len(topics), "structure": structure, "generative_calls": 0}


@lru_cache(maxsize=4)
def read_topics(directory, metadata_stamp, centroid_stamp):
    centroids = np.load(directory / "topic_vectors.npy", allow_pickle=False)
    topics = json.loads((directory / "topics.json").read_text(encoding="utf-8"))["topics"]
    return topics, centroids


def sample_topics(directory, ids, query, seeds, trace=None):
    vectors = np.load(directory / "vectors.npy", mmap_mode="r", allow_pickle=False)
    topics, centroids = read_topics(directory, (directory / "topics.json").stat().st_mtime_ns,
                                    (directory / "topic_vectors.npy").stat().st_mtime_ns)
    row_ids = {json.loads(value): i for i, value in enumerate(ids)}
    rank = []
    seed_ids = set(seeds)
    for topic, centroid in zip(topics, centroids, strict=True):
        relevance = float(query @ centroid)
        if topic["leaf"] and relevance >= 0.25:
            score = relevance + 0.03 * min(3, len(seed_ids.intersection(topic["members"])))
            rank.append((score, topic["id"], topic))
    members_by_topic = []
    for _, topic_id, topic in sorted(rank, key=lambda item: (-item[0], item[1]))[:8]:
        if trace is not None:
            trace["communities"].append({"id": topic_id, "label": topic["label"]})
        locations = [row_ids[pid] for pid in topic["members"]]
        scores = vectors[locations] @ query
        cutoff = max(0.25, float(scores.max()) * 0.55)
        ordered = sorted(zip(topic["members"], scores, strict=True), key=lambda item: (-item[1], item[0]))
        members_by_topic.append((topic_id, [pid for pid, score in ordered[:10] if score >= cutoff]))
    return [(members[i], topic_id) for i in range(4) for topic_id, members in members_by_topic
            if len(members) > i]


def diversify(directory, ids, query, order, reserved, limit, topic_by_id):
    """Keep reserved evidence and prefer distinct relevant passages for remaining slots."""
    if len(order) <= reserved:
        return order
    vectors = np.load(directory / "vectors.npy", mmap_mode="r", allow_pickle=False)
    row_ids = {json.loads(value): offset for offset, value in enumerate(ids)}
    pool = order[:300]
    matrix = vectors[[row_ids[pid] for pid in pool]]
    relevance = matrix @ query
    selected = list(range(min(reserved, len(pool))))
    pending = set(range(len(selected), len(pool)))
    repeated_topics = Counter(topic_by_id.get(pool[i]) for i in selected)
    limit = min(limit, len(pool))
    for _ in range(max(0, limit - len(selected))):
        similarity = (matrix @ matrix[selected].T).max(axis=1) if selected else np.zeros(len(pool))
        nonduplicates = [i for i in pending if similarity[i] < 0.97]
        if not nonduplicates:
            break
        best = max(nonduplicates, key=lambda i: (
            0.78 * relevance[i] - 0.22 * similarity[i]
            - 0.02 * repeated_topics.get(topic_by_id.get(pool[i]), 0), -i
        ))
        pending.remove(best)
        selected.append(best)
        repeated_topics[topic_by_id.get(pool[best])] += 1
    return [pool[i] for i in selected]


def semantic_neighbor_candidates(directory, seeds, total=24):
    desired = set(seeds)
    candidates = {}
    with (directory / "semantic_edges.jsonl").open(encoding="utf-8") as stream:
        for line in stream:
            edge = json.loads(line)
            left, right = edge["source"], edge["target"]
            if (left in desired) == (right in desired):
                continue
            seed, neighbor = (left, right) if left in desired else (right, left)
            old = candidates.get(neighbor)
            if old is None or edge["weight"] > old["weight"]:
                candidates[neighbor] = edge | {"seed_passage": seed, "target_passage": neighbor}
    return dict(sorted(candidates.items(), key=lambda pair: (-pair[1]["weight"], pair[0]))[:total])

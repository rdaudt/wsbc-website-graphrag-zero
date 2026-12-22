import json
import sqlite3
from contextlib import closing
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import faiss
import numpy as np

from .index import search


MODEL = "BAAI/bge-small-en-v1.5"
REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class LocalEmbeddings:
    base_fingerprint = f"{MODEL}@{REVISION}:bge-query-prefix-v1"
    fingerprint = base_fingerprint + ":overlong-window-v1"

    def __init__(self, allow_download=False):
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(
            MODEL, revision=REVISION, device="cpu", local_files_only=not allow_download,
            trust_remote_code=False, model_kwargs={"use_safetensors": True},
        )
        self.dimension = self.model.get_sentence_embedding_dimension()

    def audit_model_files(self):
        from huggingface_hub import snapshot_download

        from .run_manifest import file_info

        root = Path(snapshot_download(MODEL, revision=REVISION, local_files_only=True))
        return [{"path": path.relative_to(root).as_posix(), **file_info(path)}
                for path in sorted(root.rglob("*")) if path.is_file()]

    def cache_fingerprint(self, text):
        size = len(self.model.tokenizer(text, truncation=False, verbose=False)["input_ids"])
        return self.fingerprint if size > self.model.max_seq_length else self.base_fingerprint

    def passages(self, texts):
        tokenizer = self.model.tokenizer
        width = self.model.max_seq_length - tokenizer.num_special_tokens_to_add()
        offsets = tokenizer(texts, add_special_tokens=False, truncation=False,
                            return_offsets_mapping=True, verbose=False)["offset_mapping"]
        windows, weights, owners = [], [], []
        for i, (text, spans) in enumerate(zip(texts, offsets, strict=True)):
            if len(spans) <= width:
                windows.append(text)
                weights.append(1)
                owners.append(i)
                continue
            for start in range(0, len(spans), width - 16):
                end = min(start + width - 8, len(spans))
                windows.append(text[spans[start][0]:spans[end - 1][1]])
                weights.append(end - start)
                owners.append(i)
                if end == len(spans):
                    break
        vectors = self.model.encode(windows, batch_size=32, convert_to_numpy=True,
                                    normalize_embeddings=True)
        merged = np.zeros((len(texts), self.dimension), dtype=np.float32)
        for owner, vector, weight in zip(owners, vectors, weights, strict=True):
            merged[owner] += vector * weight
        return merged

    def query(self, text):
        return self.passages([QUERY_PREFIX + text])


def normalize(vectors, rows, dimension):
    vectors = np.ascontiguousarray(vectors, dtype=np.float32)
    if vectors.shape != (rows, dimension) or not np.isfinite(vectors).all():
        raise ValueError("Embedding provider returned invalid vectors")
    norms = np.linalg.norm(vectors, axis=1)
    if np.any(norms == 0) or not np.isfinite(norms).all():
        raise ValueError("Embedding provider returned invalid vector norms")
    return vectors / norms[:, None]


@lru_cache(maxsize=8)
def file_digest(path, stamp):
    return sha256(path.read_bytes()).hexdigest()


def snapshot_digest(path):
    path = path.resolve()
    stat = path.stat()
    return file_digest(path, (stat.st_mtime_ns, stat.st_size, stat.st_ino))


@lru_cache(maxsize=4)
def vector_artifacts(directory, stamps):
    index = faiss.read_index(str(directory / "passages.faiss"))
    ids = (directory / "vector_ids.jsonl").read_text(encoding="utf-8").splitlines()
    return index, ids


def load_vector_artifacts(directory):
    files = [directory / "passages.faiss", directory / "vector_ids.jsonl"]
    return vector_artifacts(directory, tuple(file.stat().st_mtime_ns for file in files))


def build_dense(database, target, cache_path, provider):
    target.mkdir(parents=True, exist_ok=True)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        rows = source.execute("""
            SELECT p.id, d.title, p.section, p.text FROM passages p
            JOIN documents d ON d.id=p.document_id ORDER BY p.id
        """).fetchall()
        snapshot = snapshot_digest(database)
    vectors = np.empty((len(rows), provider.dimension), dtype=np.float32)
    hits = 0
    with closing(sqlite3.connect(cache_path)) as cache:
        cache.execute("CREATE TABLE IF NOT EXISTS embeddings (key TEXT PRIMARY KEY, vector BLOB)")
        ordered_rows = sorted(enumerate(rows), key=lambda item: (
            len(item[1][1]) + len(item[1][2]) + len(item[1][3]), item[0]
        ))
        for start in range(0, len(ordered_rows), 64):
            pending = []
            with cache:
                for position, (_, title, section, text) in ordered_rows[start:start + 64]:
                    formatted = "\n".join([title, " > ".join(json.loads(section)), text])
                    fingerprint = (provider.cache_fingerprint(formatted)
                                   if hasattr(provider, "cache_fingerprint") else provider.fingerprint)
                    key = sha256((fingerprint + "\0" + formatted).encode()).hexdigest()
                    cached = cache.execute("SELECT vector FROM embeddings WHERE key=?", (key,)).fetchone()
                    if cached:
                        vectors[position] = np.frombuffer(cached[0], dtype=np.float32)
                        hits += 1
                    else:
                        pending.append((position, key, formatted))
                if pending:
                    batch = normalize(provider.passages([item[2] for item in pending]),
                                      len(pending), provider.dimension)
                    for (position, key, _), vector in zip(pending, batch, strict=True):
                        vectors[position] = vector
                        cache.execute("INSERT OR REPLACE INTO embeddings VALUES (?, ?)",
                                      (key, vector.tobytes()))
    index = faiss.IndexFlatIP(provider.dimension)
    index.add(vectors)
    snapshot_dir = target / snapshot
    with TemporaryDirectory(dir=target) as staging:
        stage = Path(staging)
        np.save(stage / "vectors.npy", vectors, allow_pickle=False)
        faiss.write_index(index, str(stage / "passages.faiss"))
        (stage / "vector_ids.jsonl").write_text(
            "".join(json.dumps(row[0]) + "\n" for row in rows), encoding="utf-8")
        (stage / "model.json").write_text(json.dumps({
            "fingerprint": provider.fingerprint, "dimension": provider.dimension,
            "snapshot": snapshot, "rows": len(rows),
        }), encoding="utf-8")
        snapshot_dir.mkdir(exist_ok=True)
        for path in sorted(stage.iterdir(), key=lambda path: path.name == "model.json"):
            path.replace(snapshot_dir / path.name)
    return {"snapshot": snapshot, "rows": len(rows), "cache_hits": hits, "generative_calls": 0}


def dense_search(database, connection, target, provider, query, mode, limit, budget=6000,
                 eligible=None, trace=None):
    snapshot = snapshot_digest(database)
    directory = target / snapshot
    meta = json.loads((directory / "model.json").read_text(encoding="utf-8"))
    compatible = {provider.fingerprint, getattr(provider, "base_fingerprint", provider.fingerprint)}
    if meta["fingerprint"] not in compatible:
        raise ValueError("Dense index embedding model differs from the active model")
    index, ids = load_vector_artifacts(directory)
    if index.ntotal != len(ids) or len(ids) != meta["rows"] or index.d != provider.dimension:
        raise ValueError("Dense row mapping does not match the index")
    query_vector = normalize(provider.query(query), 1, provider.dimension)
    if eligible is None:
        vector_scores, rows = index.search(query_vector, min(100, index.ntotal))
        neighbors = [(json.loads(ids[row]), float(score)) for row, score in
                     zip(rows[0], vector_scores[0], strict=True) if row >= 0]
    else:
        selected = [(i, pid) for i, value in enumerate(ids) if (pid := json.loads(value)) in eligible]
        matrix = np.load(directory / "vectors.npy", mmap_mode="r", allow_pickle=False)
        scores = matrix[[i for i, _ in selected]] @ query_vector[0] if selected else []
        neighbors = sorted(((pid, float(score)) for (_, pid), score in zip(selected, scores, strict=True)),
                           key=lambda pair: (-pair[1], pair[0]))[:100]
    lexical = search(connection, query, limit=100, budget=100000, eligible=eligible, exact_only=mode == "vector")
    exact = {row["id"]: row for row in lexical if row["retrieval_reasons"] == ["exact"]}
    lexical_rank = {row["id"]: rank for rank, row in enumerate(lexical, 1)} if mode != "vector" else {}
    vector_rank = {pid: rank for rank, (pid, score) in enumerate(neighbors, 1) if score >= 0.35}
    candidates = set(lexical_rank) | set(vector_rank)
    scores = {pid: sum(1 / (60 + rank[pid]) for rank in (lexical_rank, vector_rank) if pid in rank)
              for pid in candidates}
    order = list(exact) + sorted(candidates - exact.keys(), key=lambda pid: (-scores[pid], pid))
    topic_by_id = {}
    reserved = 0
    if mode in {"zero", "zero_structure", "zero_neighbors"}:
        from .graph import sample_topics

        if trace is not None:
            trace["seeds"].extend(order[:20])
        topic_by_id = {pid: topic for pid, topic in sample_topics(directory, ids, query_vector[0], order[:20], trace=trace)
                       if eligible is None or pid in eligible}
        reserved = max(len(exact), min(len(exact) + 1, limit - 1))
        order = list(dict.fromkeys(order[:reserved] + list(topic_by_id) + order))[:300]
    paths = {}
    if mode == "zero_neighbors":
        from .graph import semantic_neighbor_candidates

        paths = {pid: [trace] for pid, trace in semantic_neighbor_candidates(directory, order[:12]).items()
                 if eligible is None or pid in eligible}
        if trace is not None:
            trace["seeds"].extend(order[:12])
        order = list(dict.fromkeys(order[:reserved] + list(paths) + order))[:300]
    if mode == "zero_structure":
        from .structure import explicit_targets

        paths = {pid: trace for pid, trace in explicit_targets(connection, order[:12]).items()
                 if eligible is None or pid in eligible}
        reserved = max(len(exact), min(len(exact) + 1, limit - 1))
        if trace is not None:
            trace["seeds"].extend(order[:12])
        linked = sorted(paths, key=lambda pid: (
            vector_rank.get(pid, 101), pid
        ))[:3]
        order = list(dict.fromkeys(order[:reserved] + linked + order))[:300]
    if mode in {"zero", "zero_structure", "zero_neighbors"} and order:
        from .graph import diversify

        reserve = min(limit, reserved + (min(3, len(paths)) if mode == "zero_structure" else 0))
        order = diversify(directory, ids, query_vector[0], order, reserve, limit, topic_by_id)
    if trace is not None:
        trace["memberships"] = topic_by_id
        trace["paths"] = [edge for edges in paths.values() for edge in edges]
    connection.row_factory = sqlite3.Row
    results = []
    for pid in order:
        row = connection.execute("""
            SELECT p.*, d.url, d.title, d.file, d.raw_hash, d.kind, d.language
            FROM passages p JOIN documents d ON d.id=p.document_id WHERE p.id=?
        """, (pid,)).fetchone()
        if not row:
            raise ValueError("Dense index contains an unknown passage")
        count = len(row["text"].split())
        if count > budget:
            continue
        result = dict(row)
        result["section"] = json.loads(result["section"])
        result["retrieval_reasons"] = (["exact"] if pid in exact else []) + (
            ["lexical"] if pid in lexical_rank else []) + (["vector"] if pid in vector_rank else [])
        result["topic_ids"] = [topic_by_id[pid]] if pid in topic_by_id else []
        if pid in topic_by_id:
            result["retrieval_reasons"].append("topic_sampling")
        result["graph_paths"] = paths.get(pid, [])
        if pid in paths:
            result["retrieval_reasons"].append(paths[pid][0]["type"])
        result["score"] = scores.get(pid, 0)
        results.append(result)
        budget -= count
        if len(results) >= limit:
            break
    return results

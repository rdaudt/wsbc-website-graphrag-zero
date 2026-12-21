import csv
import json
import math
import os
import platform
import sqlite3
import time
from collections import defaultdict
from contextlib import closing
from hashlib import sha256

from .index import search


MODES = ("lexical", "vector", "hybrid", "zero", "zero_structure")


def evidence_metrics(ids, item, limit):
    gold = set(item["gold_passage_ids"])
    obtained = set(ids)
    hits = [pid in gold for pid in ids]
    discount = lambda rank: 1 / math.log2(rank + 1)

    def coverage(groups):
        return (sum(bool(obtained & set(g["supporting_passage_ids"])) for g in groups)
                / len(groups)) if groups else None

    ideal = sum(discount(i) for i in range(1, min(len(gold), limit) + 1))
    return {
        "hit_at_1": int(bool(hits and hits[0])),
        "mrr": next((1 / i for i, hit in enumerate(hits, 1) if hit), 0),
        "precision": sum(hits) / limit,
        "recall": sum(hits) / len(gold) if gold else None,
        "ndcg": sum(discount(i) for i, hit in enumerate(hits, 1) if hit) / ideal if ideal else None,
        "topic_recall": coverage(item.get("gold_topics", [])),
        "assertion_recall": coverage(item.get("assertions", [])),
        "unsupported_return": int(bool(ids)) if item.get("expected_coverage") == "insufficient" else None,
    }


def redundancy(results):
    previous = []
    repeats = 0
    for result in results:
        words = set(result["text"].lower().split())
        if any(len(words & seen) / len(words | seen) >= .85 for seen in previous if words | seen):
            repeats += 1
        previous.append(words)
    return repeats / len(results) if results else 0


def run(database, vectors, questions, output, modes, limit=12, *, release_id=None, provider=None):
    if not modes or set(modes) - (set(MODES) | {"zero_neighbors"}):
        raise ValueError("Unsupported evaluation mode")
    items = [json.loads(line) for line in questions.read_text(encoding="utf-8-sig").splitlines()
             if line.strip()]
    if not items:
        raise ValueError("No benchmark questions")
    entries = []
    model_load_ms = 0.0
    cold_ms = {}
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        known = {row[0] for row in connection.execute("SELECT id FROM passages")}
        for item in items:
            labels = set(item["gold_passage_ids"])
            for group in item.get("gold_topics", []) + item.get("assertions", []):
                labels.update(group["supporting_passage_ids"])
            if labels - known:
                raise ValueError(f"Stale evidence in {item['query_id']}")
        if set(modes) - {"lexical"}:
            from .dense import LocalEmbeddings, dense_search

            initial = time.perf_counter()
            if provider is None:
                provider = LocalEmbeddings()
                model_load_ms = (time.perf_counter() - initial) * 1000

        def retrieve(query, mode):
            if mode == "lexical":
                return search(connection, query, limit)
            return dense_search(database, connection, vectors, provider, query, mode, limit)

        for mode in modes:
            start = time.perf_counter()
            retrieve(items[0]["question"], mode)
            cold_ms[mode] = (time.perf_counter() - start) * 1000
        for item in items:
            for mode in modes:
                start = time.perf_counter()
                results = retrieve(item["question"], mode)
                duration = (time.perf_counter() - start) * 1000
                ids = [row["id"] for row in results]
                entries.append({
                    "query_id": item["query_id"], "mode": mode, "split": item.get("split", "dev"),
                    "class": item["class"], "latency_ms": duration, "generative_calls": 0,
                    "query_embedding_calls": int(mode != "lexical"), "passage_ids": ids,
                    "redundancy": redundancy(results), **evidence_metrics(ids, item, limit),
                })
    groups = defaultdict(list)
    for entry in entries:
        groups[(entry["split"], entry["class"], entry["mode"])].append(entry)
    aggregates = []
    for (split, category, mode), rows in sorted(groups.items()):
        latencies = sorted(row["latency_ms"] for row in rows)
        stats = {"split": split, "class": category, "mode": mode, "queries": len(rows),
                 "p50_ms": latencies[math.ceil(len(rows) * .5) - 1],
                 "p95_ms": latencies[math.ceil(len(rows) * .95) - 1]}
        for field in ("precision", "recall", "ndcg", "mrr", "hit_at_1", "topic_recall",
                      "assertion_recall", "unsupported_return", "redundancy"):
            values = [row[field] for row in rows if row[field] is not None]
            stats[field] = sum(values) / len(values) if values else None
        aggregates.append(stats)
    summary = {"snapshot": sha256(database.read_bytes()).hexdigest(), "limit": limit, "release_id": release_id, "modes": list(modes),
               "review_statuses": sorted({q.get("review_status", "unknown") for q in items}),
               "questions_digest": sha256(questions.read_bytes()).hexdigest(),
               "model": provider.fingerprint if provider else None, "generative_calls": 0,
               "aggregates": aggregates, "initial_query_ms": cold_ms,
               "model_load_ms": model_load_ms,
               "environment": {"os": platform.platform(), "machine": platform.machine(),
                               "processor": platform.processor(), "logical_cpus": os.cpu_count(),
                               "python": platform.python_version()},
               "warmup": "One initial query per mode; OS and model file caches are not flushed."}
    output.mkdir(parents=True, exist_ok=True)
    (output / "report.json").write_text(json.dumps(summary | {"results": entries}, indent=2), encoding="utf-8")
    with (output / "queries.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(entries[0]))
        writer.writeheader()
        writer.writerows(entries)
    lines = ["# Retrieval comparison", "", f"Snapshot {summary['snapshot']}", "",
             "| Split | Class | Mode | Queries | nDCG | p95 ms |", "|---|---|---|---:|---:|---:|"]
    for group in aggregates:
        score = f"{group['ndcg']:.3f}" if group["ndcg"] is not None else "n/a"
        lines.append(f"| {group['split']} | {group['class']} | {group['mode']} | {group['queries']} "
                     f"| {score} | {group['p95_ms']:.1f} |")
    (output / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary

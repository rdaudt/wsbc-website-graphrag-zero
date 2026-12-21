import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

from .corpus import audit
from .index import build, search


def review_wrappers(records, legacy):
    for record in records:
        if record["reason"] == "included" and legacy.get(record["url"]) == "pdf_wrapper":
            record["reason"] = "review_prior_pdf_wrapper"
            del record["page"]
        yield record


def main():
    cli = argparse.ArgumentParser()
    commands = cli.add_subparsers(dest="command", required=True)
    for name in ("audit", "build", "refresh"):
        command = commands.add_parser(name)
        command.add_argument("--manifest", type=Path, default=Path("data/crawl_index.jsonl"))
        command.add_argument("--root", type=Path, default=Path("data"))
        command.add_argument("--html-root", type=Path, default=Path("data/raw"))
        command.add_argument("--index", type=Path, default=Path("data/snapshots/lexical.sqlite"))
        command.add_argument("--details", action="store_true")
    for name in ("audit", "build", "refresh"):
        commands.choices[name].add_argument("--legacy-exclusions", type=Path)
    refresh_cli = commands.choices["refresh"]
    refresh_cli.add_argument("--vectors", type=Path, default=Path("data/snapshots/dense"))
    refresh_cli.add_argument("--cache", type=Path, default=Path("data/cache/embeddings.sqlite"))
    restore = commands.add_parser("rollback")
    restore.add_argument("--snapshot", required=True)
    restore.add_argument("--index", type=Path, default=Path("data/snapshots/lexical.sqlite"))
    restore.add_argument("--vectors", type=Path, default=Path("data/snapshots/dense"))
    model = commands.add_parser("setup-model")
    dense = commands.add_parser("build-dense")
    dense.add_argument("--index", type=Path, default=Path("data/snapshots/lexical.sqlite"))
    dense.add_argument("--vectors", type=Path, default=Path("data/snapshots/dense"))
    dense.add_argument("--cache", type=Path, default=Path("data/cache/embeddings.sqlite"))
    graph = commands.add_parser("build-graph")
    graph.add_argument("--index", type=Path, default=Path("data/snapshots/lexical.sqlite"))
    graph.add_argument("--vectors", type=Path, default=Path("data/snapshots/dense"))
    graph.add_argument("--k", type=int, default=15)
    graph.add_argument("--threshold", type=float, default=0.45)
    graph.add_argument("--seed", type=int, default=42)
    graph.add_argument("--resolution", type=float, default=1.0)
    graph.add_argument("--max-depth", type=int, default=3)
    graph.add_argument("--min-split", type=int, default=40)
    runner = commands.add_parser("eval")
    runner.add_argument("--questions", type=Path, required=True)
    runner.add_argument("--index", type=Path, default=Path("data/snapshots/lexical.sqlite"))
    runner.add_argument("--vectors", type=Path, default=Path("data/snapshots/dense"))
    runner.add_argument("--output", type=Path, default=Path("data/eval/run"))
    runner.add_argument("--modes", default="lexical,vector,hybrid,zero,zero_structure")
    command = commands.add_parser("search")
    command.add_argument("--vectors", type=Path, default=Path("data/snapshots/dense"))
    command.add_argument("--query", required=True)
    command.add_argument("--index", type=Path, default=Path("data/snapshots/lexical.sqlite"))
    command.add_argument("--mode", choices=["lexical", "vector", "hybrid", "zero", "zero_structure", "zero_neighbors"], default="lexical")
    command.add_argument("--limit", type=int, choices=range(1, 51), default=12)
    args = cli.parse_args()
    if args.command == "setup-model":
        from .dense import LocalEmbeddings

        output = {"model": LocalEmbeddings(allow_download=True).fingerprint}
    elif args.command == "build-dense":
        from .dense import LocalEmbeddings, build_dense

        output = build_dense(args.index, args.vectors, args.cache, LocalEmbeddings())
    elif args.command == "build-graph":
        from .graph import build_graph

        output = build_graph(args.index, args.vectors, k=args.k, threshold=args.threshold,
                             seed=args.seed, resolution=args.resolution, max_depth=args.max_depth,
                             min_split=args.min_split)
    elif args.command == "rollback":
        from .refresh import rollback

        output = rollback(args.index, args.vectors, args.snapshot)
    elif args.command == "eval":
        from .evaluation import run

        output = run(args.index, args.vectors, args.questions, args.output, args.modes.split(","))
    elif args.command == "search":
        with closing(sqlite3.connect(args.index.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            if args.mode == "lexical":
                results = search(conn, args.query, args.limit)
            else:
                from .dense import LocalEmbeddings, dense_search

                results = dense_search(args.index, conn, args.vectors, LocalEmbeddings(),
                                       args.query, args.mode, args.limit)
        output = {"mode": args.mode, "results": results, "generative_calls": 0}
    else:
        legacy_path = args.legacy_exclusions or args.root / "excluded.jsonl"
        legacy = {}
        if legacy_path.is_file():
            with legacy_path.open(encoding="utf-8-sig") as stream:
                for line in stream:
                    if line.strip():
                        row = json.loads(line)
                        legacy[row["url"]] = row["reason"]
        records = review_wrappers(audit(args.manifest, args.root, args.html_root), legacy)
        if args.command == "build":
            output = {"counts": build(records, args.index)}
        elif args.command == "refresh":
            from .refresh import refresh

            output = refresh(records, args.index, args.vectors, args.cache)
        else:
            counts = Counter()
            details = []
            disagreements = Counter()
            for record in records:
                counts[record["reason"]] += 1
                previous = legacy.get(record["url"])
                reason = record["reason"]
                if previous and previous != reason:
                    disagreements[f"{previous} -> {reason}"] += 1
                if args.details:
                    detail = {key: value for key, value in record.items() if key != "page"}
                    if previous:
                        detail["legacy_exclusion"] = previous
                    details.append(detail)
            output = {"counts": dict(counts), "legacy_exclusion_disagreements": dict(disagreements)}
            if args.details:
                output["records"] = details
    print(json.dumps(output, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()

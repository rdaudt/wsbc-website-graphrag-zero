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
    graph_map = commands.add_parser("build-graph-map")
    graph_map.add_argument("--index", type=Path, default=Path("data/snapshots/lexical.sqlite"))
    graph_map.add_argument("--vectors", type=Path, default=Path("data/snapshots/dense"))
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
    pipeline = commands.add_parser("run")
    pipeline.add_argument("--manifest", type=Path, default=Path("data/crawl_index.jsonl"))
    pipeline.add_argument("--root", type=Path, default=Path("data"))
    pipeline.add_argument("--html-root", type=Path, default=Path("data/raw"))
    pipeline.add_argument("--legacy-exclusions", type=Path)
    pipeline.add_argument("--cache", type=Path, default=Path("data/cache/embeddings.sqlite"))
    pipeline.add_argument("--snapshots", type=Path, default=Path("data/snapshots"))
    pipeline.add_argument("--runs", type=Path, default=Path("data/runs"))
    pipeline.add_argument("--parent-run")
    pipeline.add_argument("--questions", type=Path)
    pipeline.add_argument("--modes", default="lexical,vector,hybrid,zero,zero_structure")
    pipeline.add_argument("--publish", action="store_true")
    runs = commands.add_parser("runs")
    runs.add_argument("--root", type=Path, default=Path("data/runs"))
    runs.add_argument("--snapshots", type=Path, default=Path("data/snapshots"))
    runs.add_argument("--output", type=Path)
    runs.add_argument("action", choices=["show", "verify", "recover", "export"])
    runs.add_argument("run_id")
    release = commands.add_parser("release-rollback")
    release.add_argument("release_id")
    release.add_argument("--snapshots", type=Path, default=Path("data/snapshots"))
    release.add_argument("--runs", type=Path, default=Path("data/runs"))
    args = cli.parse_args()

    if args.command == "run":
        from .pipeline import run_pipeline

        print(json.dumps(run_pipeline(args), indent=2))
        return
    if args.command == "runs":
        from .run_manifest import atomic_json, file_info, load_manifest, read_events, recover_run, verify_run

        if args.action in {"verify", "export"}:
            result = verify_run(args.root, args.run_id)
            if result.get("release_id"):
                from .releases import read_release

                release = read_release(args.snapshots, result["release_id"], verify=True)
                if release.build_run_id != result["run_id"]:
                    raise ValueError("Release build-run reference does not match")
            if result.get("evaluated_release_id"):
                from .releases import read_release

                evaluated = read_release(args.snapshots, result["evaluated_release_id"], verify=True)
                if evaluated.build_run_id not in result["parents"]:
                    raise ValueError("Evaluation release is missing its build-run reference")
            if result["kind"] == "rollback" and result.get("publication"):
                from .releases import read_release

                published = result["publication"]["release_id"]
                target = read_release(args.snapshots, published, verify=True)
                if (result.get("rollback_release_id") != published
                        or target.build_run_id not in result["parents"]):
                    raise ValueError("Rollback target is missing its build-run reference")
            if args.action == "export":
                if not args.output:
                    raise ValueError("Run export requires --output")
                path, _ = load_manifest(args.root, args.run_id)
                args.output.parent.mkdir(parents=True, exist_ok=True)
                atomic_json(args.output, {"manifest": result, "events": read_events(path),
                                          "manifest_fingerprint": file_info(path / "manifest.json")})
                result = {"export": str(args.output), **file_info(args.output)}
        elif args.action == "recover":
            from .releases import pointer

            active = pointer(args.snapshots)
            if active and active["publication_run_id"] == args.run_id:
                from .releases import read_release

                read_release(args.snapshots, active["release_id"], verify=True)
            result = recover_run(args.root, args.run_id, active)
        else:
            _, result = load_manifest(args.root, args.run_id)
        print(json.dumps(result, indent=2))
        return
    if args.command == "release-rollback":
        from .releases import pointer, publish, read_release
        from .run_manifest import RunRecorder, verify_run

        previous = pointer(args.snapshots)
        target = read_release(args.snapshots, args.release_id)
        origin = verify_run(args.runs, target.build_run_id)
        if origin.get("release_id") != target.release_id:
            raise ValueError("Rollback target does not match its producing run")
        with RunRecorder(args.runs, "rollback", parents=[target.build_run_id]) as record:
            record.summary["rollback_release_id"] = target.release_id
            output = publish(args.snapshots, args.release_id, record, previous, "rollback")
        print(json.dumps(output, indent=2))
        return
    active = None
    if args.command in {"search", "eval"} and (
        args.index == Path("data/snapshots/lexical.sqlite") and
        args.vectors == Path("data/snapshots/dense")
    ):
        from .releases import active_release

        active = active_release(args.index.parent, args.index, args.vectors)
        args.index, args.vectors = active.database, active.vectors
    if args.command == "search":
        output = execute(args)
        if active:
            output.update(active.provenance())
    elif args.command in {"audit", "build", "build-dense", "build-graph", "refresh", "eval", "rollback"}:
        from .run_manifest import RunRecorder, file_info

        parents = [active.build_run_id] if active and active.build_run_id else []
        if args.command == "eval":
            args.release_id = active.release_id if active else None
        with RunRecorder(Path("data/runs"), args.command, parents=parents) as record:
            if active and active.release_id:
                record.summary["evaluated_release_id"] = active.release_id
            input_names = ("manifest", "questions", "index")
            for name in input_names:
                item = getattr(args, name, None)
                if item and item.is_file():
                    record.summary.setdefault("observed_inputs", {})[name] = file_info(item)
            with record.stage(args.command) as info:
                output = execute(args)
                info.update({key: output[key] for key in
                             ("counts", "snapshot", "rows", "cache_hits", "generative_calls", "questions_digest")
                             if key in output})
                if args.command == "eval":
                    for name in ("report.json", "queries.csv", "report.md"):
                        record.freeze("evaluation_report", args.output / name, "evaluation/" + name)
            output["run_id"] = record.id
    else:
        output = execute(args)
    print(json.dumps(output, ensure_ascii=True, indent=2))


def execute(args):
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
    elif args.command == "build-graph-map":
        from hashlib import sha256
        from .graph_layout import compute_graph_map

        snapshot = sha256(args.index.read_bytes()).hexdigest()
        output = compute_graph_map(args.index, args.vectors / snapshot,
                                   args.vectors / snapshot / "graph_map.json")
    elif args.command == "rollback":
        from .refresh import rollback

        output = rollback(args.index, args.vectors, args.snapshot)
    elif args.command == "eval":
        from .evaluation import run

        output = run(args.index, args.vectors, args.questions, args.output, args.modes.split(","),
                     release_id=args.release_id)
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
    return output


if __name__ == "__main__":
    main()

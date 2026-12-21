"""Build and verify a complete search release without changing ranking."""

import hashlib
import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from .corpus import audit
from .dense import LocalEmbeddings, build_dense, load_vector_artifacts
from .graph import build_graph
from .index import build
from .releases import pointer, publish, read_release, release_metadata
from .run_manifest import RunRecorder, atomic_json, contained, file_info, verify_run


def capture_corpus(args, recorder):
    frozen = recorder.freeze("crawl_index", args.manifest, "inputs/crawl_index.jsonl")
    previous = args.legacy_exclusions or args.root / "excluded.jsonl"
    legacy = {}
    if previous.is_file():
        override = recorder.freeze("prior_exclusions", previous, "inputs/excluded.jsonl")
        for line in (recorder.path / override["path"]).read_text(encoding="utf-8-sig").splitlines():
            if line.strip():
                row = json.loads(line)
                legacy[row["url"]] = row["reason"]
    raw_dir = recorder.path / "inputs" / "raw"
    raw_dir.mkdir()

    def keep_raw(path, raw):
        digest = hashlib.sha256(raw).hexdigest()
        relative = f"inputs/raw/{digest}.html"
        if not (recorder.path / relative).exists():
            (recorder.path / relative).write_bytes(raw)
        return {"raw_artifact": relative, "raw_hash": digest, "raw_bytes": len(raw)}

    for row in audit(recorder.path / frozen["path"], args.root, args.html_root, capture_raw=keep_raw):
        if row["reason"] == "included" and legacy.get(row["url"]) == "pdf_wrapper":
            row["reason"] = "review_prior_pdf_wrapper"
            del row["page"]
        yield row


def validate(database, vectors, digest, lineage):
    import numpy as np

    folder = vectors / digest
    index, encoded_ids = load_vector_artifacts(folder)
    ids = [json.loads(value) for value in encoded_ids]
    model = json.loads((folder / "model.json").read_bytes())
    matrix = np.load(folder / "vectors.npy", mmap_mode="r", allow_pickle=False)
    centroids = np.load(folder / "topic_vectors.npy", mmap_mode="r", allow_pickle=False)
    topics = json.loads((folder / "topics.json").read_bytes())["topics"]
    with closing(sqlite3.connect(database)) as db:
        if db.execute("PRAGMA integrity_check").fetchone() != ("ok",) or db.execute(
                "PRAGMA foreign_key_check").fetchone():
            raise ValueError("SQLite integrity check failed")
        original = [r[0] for r in db.execute("SELECT id FROM passages ORDER BY id")]
        if (ids != original or index.ntotal != len(ids) or index.d != model["dimension"]
                or matrix.shape != (len(ids), index.d) or model["rows"] != len(ids)
                or not np.isfinite(matrix).all() or not np.isfinite(centroids).all()
                or model["snapshot"] != digest or centroids.shape != (len(topics), index.d)):
            raise ValueError("Vector or topic artifacts disagree with the database")
        if db.execute("""SELECT 1 FROM passages p JOIN documents d ON d.id=p.document_id
                         WHERE substr(d.normalized,p.start+1,p.end-p.start)!=p.text LIMIT 1""").fetchone():
            raise ValueError("Unverifiable passage span")
        docs = {url: (key, raw_hash) for key, url, raw_hash in db.execute(
            "SELECT id,url,raw_hash FROM documents")}
        aliases = {url: (key, raw_hash) for url, key, raw_hash in db.execute(
            "SELECT url,document_id,raw_hash FROM aliases")}
        sections = {row[0] for row in db.execute("SELECT DISTINCT section_id FROM passages")}
        db_audit = Counter(db.execute("SELECT url,file,reason FROM audit"))
    known = set(ids)
    topic_depth = {t["id"]: t["depth"] for t in topics}
    membership = Counter(member for t in topics if t["leaf"] for member in t["members"])
    if (len(topic_depth) != len(topics) or membership != Counter(ids)
            or sum(t["parent_id"] is None for t in topics) != 1
            or any(t["depth"] != (0 if t["parent_id"] is None else topic_depth.get(t["parent_id"], -2) + 1)
                   for t in topics)
            or any(not set(t["members"]).issubset(known) for t in topics)):
        raise ValueError("Topic lineage is inconsistent")
    nodes = known | sections | {key for key, _ in docs.values()}
    for name, endpoints in (("semantic_edges.jsonl", known), ("structural_edges.jsonl", nodes)):
        with (folder / name).open(encoding="utf-8") as stream:
            for line in stream:
                edge = json.loads(line)
                if edge["source"] not in endpoints or ("target" in edge and edge["target"] not in endpoints):
                    raise ValueError("Graph edge references an unknown node")
    if Counter((row["url"], row["file"], row["reason"]) for row in lineage) != db_audit:
        raise ValueError("Audit records do not reconcile")
    sources = docs | aliases
    for row in lineage:
        if row["reason"] == "included":
            key, digest = sources[row["url"]]
            if row["raw_hash"] != digest:
                raise ValueError("Passage source differs from audited bytes")
            row["canonical_document_id"] = key
            row["alias"] = row["url"] in aliases


def run_pipeline(args, provider_factory=LocalEmbeddings):
    root = args.snapshots.resolve()
    root.mkdir(parents=True, exist_ok=True)
    releases = root / "releases"
    releases.mkdir(exist_ok=True)
    current = pointer(root)
    configuration = {
        "chunk_words": 320, "crawl": False, "publish": args.publish,
        "graph": {"k": 15, "threshold": .45, "seed": 42, "resolution": 1.0,
                  "max_depth": 3, "min_split": 40},
        "evaluation": {"limit": 12, "modes": args.modes.split(",")} if args.questions else None,
    }
    marker = args.manifest.parent / "crawl_lineage.json"
    linked = json.loads(marker.read_bytes())["run_id"] if marker.is_file() else None
    parents = [parent for parent in dict.fromkeys((args.parent_run, linked)) if parent]
    for parent in parents:
        ancestor = verify_run(args.runs, parent)
        if parent == linked:
            inputs = [item for item in ancestor["artifacts"] if item["role"] == "crawl_index"]
            if not inputs or any(file_info(args.manifest) != {key: item[key] for key in ("bytes", "sha256")}
                                 for item in inputs):
                raise ValueError("Crawl manifest differs from recorded acquisition")
    with RunRecorder(args.runs, "build_release", configuration, parents) as recorder:
        with TemporaryDirectory(dir=releases) as temporary:
            stage = Path(temporary) / "release"
            stage.mkdir()
            database, vectors = stage / "lexical.sqlite", stage / "dense"
            lineage = []
            with recorder.stage("audit") as info:
                records = list(capture_corpus(args, recorder))
                lineage = [{key: value for key, value in row.items() if key != "page"} for row in records]
                info["counts"] = dict(Counter(row["reason"] for row in lineage))
                for relative in sorted({row["raw_artifact"] for row in lineage if "raw_artifact" in row}):
                    recorder.register_file("raw_html", recorder.path / relative, checkpoint=False)
                corpus_file = recorder.path / "corpus.jsonl"
                write_corpus(corpus_file, lineage)
            with recorder.stage("lexical") as info:
                info["counts"] = build(records, database)
                del records
            with recorder.stage("embeddings") as info:
                provider = provider_factory()
                info.update(build_dense(database, vectors, args.cache, provider))
                info["model_fingerprint"] = provider.fingerprint
                info["dimension"] = provider.dimension
                if hasattr(provider, "audit_model_files"):
                    model_inventory = recorder.path / "model-inputs.json"
                    atomic_json(model_inventory, {"fingerprint": provider.fingerprint,
                                                  "files": provider.audit_model_files()})
                    recorder.register_file("model_input_inventory", model_inventory)
                info["cache_misses"] = info["rows"] - info["cache_hits"]
                database_digest = info["snapshot"]
            with recorder.stage("graphs") as info:
                info.update(build_graph(database, vectors, **configuration["graph"]))
            with recorder.stage("validate"):
                validate(database, vectors, database_digest, lineage)
                write_corpus(corpus_file, lineage)
                recorder.register_file("corpus_lineage", corpus_file)
            metadata = release_metadata(stage, recorder.id, database_digest, configuration)
            atomic_json(stage / "snapshot.json", metadata)
            release_id = metadata["release_id"]
            if args.questions:
                from .evaluation import run

                with recorder.stage("evaluation") as info:
                    dataset = recorder.freeze("questions", args.questions, "inputs/questions.jsonl")
                    output = recorder.path / "evaluation"
                    result = run(database, vectors, recorder.path / dataset["path"], output,
                                 configuration["evaluation"]["modes"], release_id=release_id,
                                 provider=provider)
                    for report in sorted(output.iterdir()):
                        recorder.register_file("evaluation_report", report)
                    info.update(questions_digest=result["questions_digest"], generative_calls=0)
            else:
                recorder.event("evaluation", "skipped")
            destination = contained(releases, release_id)
            stage.rename(destination)
            read_release(root, release_id, verify=True)
            recorder.freeze("snapshot_manifest", destination / "snapshot.json", "snapshot.json")
            recorder.summary["release_id"] = release_id
            recorder.event("release", "ready", {"release_id": release_id})
            if args.publish:
                publish(root, release_id, recorder, current)
            else:
                recorder.event("publication", "skipped")
    return {"run_id": recorder.id, "release_id": release_id, "published": args.publish}


def write_corpus(path, rows):
    with path.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row) + "\n")

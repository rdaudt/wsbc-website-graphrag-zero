import json
from argparse import Namespace
from pathlib import Path

import numpy as np
import pytest

from app import api
from app.pipeline import run_pipeline
from app.releases import active_release, pointer, publish
from app.run_manifest import RunRecorder, read_events, recover_run, verify_run


class FixtureEmbeddings:
    fingerprint = "manifest-fixture-v1"
    dimension = 2

    def passages(self, texts):
        return np.array([[1.0, 0.0] if "Harness" in text else [0.0, 1.0]
                         for text in texts], dtype=np.float32)

    def query(self, text):
        return self.passages([text])


def options(tmp_path):
    fixture = Path(__file__).parent / "fixtures"
    return Namespace(snapshots=tmp_path / "snapshots", runs=tmp_path / "runs",
                     manifest=fixture / "manifest.jsonl", root=fixture, html_root=fixture / "raw",
                     legacy_exclusions=None, cache=tmp_path / "cache.sqlite", parent_run=None,
                     publish=True, questions=None, modes="lexical")


def test_published_passage_traces_to_frozen_bytes_and_rolls_back(tmp_path, monkeypatch):
    args = options(tmp_path)
    first = run_pipeline(args, FixtureEmbeddings)
    result = verify_run(args.runs, first["run_id"])
    assert result["status"] == "succeeded"
    assert result["release_id"] == first["release_id"]
    selected = active_release(args.snapshots, args.snapshots / "lexical.sqlite", args.snapshots / "dense")
    assert selected.build_run_id == first["run_id"]
    monkeypatch.setattr(api, "DATABASE", args.snapshots / "lexical.sqlite")
    monkeypatch.setattr(api, "DENSE", args.snapshots / "dense")
    monkeypatch.setattr(api, "embeddings", FixtureEmbeddings)
    response = api.retrieve(api.SearchRequest(query="Harness use", mode="zero_structure"))
    assert response["release_id"] == first["release_id"]
    assert response["build_run_id"] == first["run_id"]
    passage = response["results"][0]
    graph_token = api.bound_release.set(selected)
    try:
        graph_response = api.full_graph_map()
        graph_map = json.loads(Path(graph_response.path).read_text(encoding="utf-8"))
        assert graph_response.headers["x-graph-release"] == first["release_id"]
        assert len(graph_map["nodes"]) == 3
        assert all(edge["source"] in {node["id"] for node in graph_map["nodes"]}
                   and edge["target"] in {node["id"] for node in graph_map["nodes"]}
                   for edge in graph_map["edges"])
        graph_hits = api.search_graph_nodes("Harness")
        assert graph_hits["results"]
        assert graph_hits["results"][0]["id"] == passage["id"]
        detail = api.full_graph_node(passage["id"])
        assert detail["community_id"] == graph_hits["results"][0]["community_id"]
        assert detail["url"] == passage["url"]
    finally:
        api.bound_release.reset(graph_token)
    folder = args.runs / first["run_id"]
    corpus = [json.loads(line) for line in (folder / "corpus.jsonl").read_text().splitlines()]
    row = next(row for row in corpus if row["url"] == passage["url"])
    assert row["canonical_document_id"] == passage["document_id"]
    assert row["raw_hash"] == passage["raw_hash"]
    assert any(row["reason"] == "pdf_wrapper" for row in corpus)
    assert b"Harness" in (folder / row["raw_artifact"]).read_bytes()
    question = tmp_path / "question.jsonl"
    question.write_text(json.dumps({"query_id": "test", "question": "Harness use", "class": "exact",
                                    "gold_passage_ids": [passage["id"]]}) + "\n")
    args.questions = question
    second = run_pipeline(args, FixtureEmbeddings)
    assert second["release_id"] != first["release_id"]
    report = json.loads((args.runs / second["run_id"] / "evaluation/report.json").read_bytes())
    assert report["release_id"] == second["release_id"]
    with RunRecorder(args.runs, "rollback") as recorder:
        publish(args.snapshots, first["release_id"], recorder, pointer(args.snapshots), "rollback")
    assert pointer(args.snapshots)["release_id"] == first["release_id"]
    assert verify_run(args.runs, recorder.id)["status"] == "succeeded"


def test_failed_build_does_not_change_active_pointer(tmp_path):
    args = options(tmp_path)
    run_pipeline(args, FixtureEmbeddings)
    before = pointer(args.snapshots)

    def fail():
        raise RuntimeError("secret must not occur in manifest")

    with pytest.raises(RuntimeError):
        run_pipeline(args, fail)
    runs = [json.loads(p.read_bytes()) for p in args.runs.glob("*/manifest.json")]
    failed = next(r for r in runs if r["status"] == "failed")
    assert verify_run(args.runs, failed["run_id"])["status"] == "failed"
    assert b"secret" not in (args.runs / failed["run_id"] / "events.jsonl").read_bytes()
    assert pointer(args.snapshots) == before


def test_artifact_changes_detected(tmp_path):
    with RunRecorder(tmp_path, "fixture") as recorder:
        file = recorder.path / "file.txt"
        file.write_text("first")
        recorder.register_file("test", file)
    assert verify_run(tmp_path, recorder.id)["status"] == "succeeded"
    file.write_text("other")
    with pytest.raises(ValueError, match="Artifact changed"):
        verify_run(tmp_path, recorder.id)


def test_abandoned_run_recovers_torn_tail(tmp_path):
    recorder = RunRecorder(tmp_path, "fixture")
    recorder.__enter__()
    with pytest.raises(OSError):
        recover_run(tmp_path, recorder.id)
    recorder.lock.__exit__(None, None, None)
    with (recorder.path / "events.jsonl").open("ab") as stream:
        stream.write(b'{"partial')
    assert recover_run(tmp_path, recorder.id)["status"] == "interrupted"
    assert verify_run(tmp_path, recorder.id)["status"] == "interrupted"
    assert (recorder.path / "torn-event.bin").read_bytes() == b'{"partial'
    assert read_events(recorder.path)[-1]["details"]["recovered"]

def test_stale_publication_and_changed_release_are_rejected(tmp_path):
    from app.releases import read_release

    args = options(tmp_path)
    first = run_pipeline(args, FixtureEmbeddings)
    before = pointer(args.snapshots)
    with pytest.raises(ValueError, match="Active release changed"):
        with RunRecorder(args.runs, "rollback") as recorder:
            publish(args.snapshots, first["release_id"], recorder, None, "rollback")
    assert pointer(args.snapshots) == before
    release = read_release(args.snapshots, first["release_id"], verify=True)
    with release.database.open("ab") as stream:
        stream.write(b"changed")
    with pytest.raises(ValueError, match="Release artifact changed"):
        read_release(args.snapshots, first["release_id"], verify=True)



def test_cli_rollback_verifies_target_and_producing_run(tmp_path, monkeypatch, capsys):
    from app.cli import main
    from app.run_manifest import load_manifest

    args = options(tmp_path)
    first = run_pipeline(args, FixtureEmbeddings)
    second = run_pipeline(args, FixtureEmbeddings)
    assert pointer(args.snapshots)["release_id"] == second["release_id"]

    def invoke(*argv):
        monkeypatch.setattr("sys.argv", ["app.cli", *map(str, argv)])
        main()
        return json.loads(capsys.readouterr().out)

    output = invoke("release-rollback", first["release_id"], "--runs", args.runs,
                    "--snapshots", args.snapshots)
    run_id = output["publication_run_id"]
    _, rollback = load_manifest(args.runs, run_id)
    assert rollback["rollback_release_id"] == first["release_id"]
    assert rollback["parents"] == [first["run_id"]]
    flags = ("--root", args.runs, "--snapshots", args.snapshots)
    assert invoke("runs", *flags, "verify", run_id)["status"] == "succeeded"
    database = args.snapshots / "releases" / first["release_id"] / "lexical.sqlite"
    database.unlink()
    with pytest.raises(ValueError, match="Release artifact inventory mismatch"):
        invoke("runs", *flags, "verify", run_id)
    export = tmp_path / "invalid-export.json"
    with pytest.raises(ValueError, match="Release artifact inventory mismatch"):
        invoke("runs", *flags, "--output", export, "export", run_id)
    assert not export.exists()


def test_build_reconciles_acquisition_bytes_across_resumed_runs(tmp_path, monkeypatch):
    from app import crawl as crawler
    from app.run_manifest import atomic_json

    args = options(tmp_path)
    args.root = tmp_path / "crawl"
    args.html_root = args.root / "raw"
    args.manifest = args.root / "crawl_index.jsonl"
    monkeypatch.setattr(crawler, "SEEDS", ("/en/fixture?variant=1", "/en/fixture?variant=2"))

    class Client:
        def fetch(self, url, kind):
            assert kind == "page"
            title = "Harness" if url.endswith("1") else "Inspection log"
            return url, 200, "text/html", f"<main><h1>{title}</h1><p>Evidence.</p></main>".encode()

    with RunRecorder(args.runs, "crawl") as first:
        assert crawler.crawl(args.root, Client(), limit=1, recorder=first) == 1
        first.freeze("crawl_index", args.manifest, "crawl_index.jsonl")

    with RunRecorder(args.runs, "crawl", parents=[first.id]) as second:
        assert crawler.crawl(args.root, Client(), limit=1, resume=True, recorder=second) == 1
        rows = [json.loads(line) for line in args.manifest.read_text(encoding="utf-8").splitlines()]
        # Force reconciliation to find the first page's receipt in its producing attempt.
        del rows[0]["raw_hash"]
        args.manifest.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        second.freeze("crawl_index", args.manifest, "crawl_index.jsonl")
    atomic_json(args.root / "crawl_lineage.json", {"run_id": second.id})
    rows = [json.loads(line) for line in args.manifest.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 2 and rows[0]["file"] != rows[1]["file"]
    assert "raw_hash" not in rows[0] and "raw_hash" in rows[1]
    completed = run_pipeline(args, FixtureEmbeddings)
    record = verify_run(args.runs, completed["run_id"])
    assert record["parents"] == [second.id]
    lineage = args.runs / completed["run_id"] / "corpus.jsonl"
    assert {json.loads(line)["acquisition_status"] for line in lineage.read_text().splitlines()} == {"verified"}

    before = pointer(args.snapshots)
    (args.root / rows[0]["file"]).write_text("<main><h1>Altered content</h1><p>Evidence.</p></main>")
    with pytest.raises(ValueError, match="Captured HTML differs from recorded acquisition"):
        run_pipeline(args, FixtureEmbeddings)
    assert pointer(args.snapshots) == before
    failed = next(result for path in args.runs.glob("*/manifest.json")
                  if (result := json.loads(path.read_bytes()))["status"] == "failed")
    assert verify_run(args.runs, failed["run_id"])["status"] == "failed"

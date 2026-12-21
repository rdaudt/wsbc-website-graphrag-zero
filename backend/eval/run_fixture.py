"""Run the checked-in fixture through all five modes using local BGE weights."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from app.corpus import audit
from app.dense import LocalEmbeddings, build_dense
from app.evaluation import MODES, run
from app.graph import build_graph
from app.index import build


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("data/smoke"))
    config = parser.parse_args()
    fixture = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
    config.out.mkdir(parents=True, exist_ok=True)
    database = config.out / "lexical.sqlite"
    vectors = config.out / "dense"
    cache = config.out / "embeddings.sqlite"
    corpus = build(audit(fixture / "manifest.jsonl", fixture, fixture / "raw"), database)
    dense = build_dense(database, vectors, cache, LocalEmbeddings())
    graph = build_graph(database, vectors)
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        ids = dict(connection.execute("""
            SELECT d.title,p.id FROM passages p JOIN documents d ON d.id=p.document_id
            WHERE p.start=0
        """))
    questions = [
        {"query_id": "F01", "class": "exact", "question": "Harness use",
         "gold_passage_ids": [ids["Harness use"]], "split": "fixture"},
        {"query_id": "F02", "class": "linked", "split": "fixture",
         "question": "How can I inspect the harness and document a defect?",
         "gold_passage_ids": [ids["Harness use"], ids["Inspection log"]],
         "gold_topics": [
             {"label": "equipment inspection", "supporting_passage_ids": [ids["Harness use"]]},
             {"label": "recording and reporting", "supporting_passage_ids": [ids["Inspection log"]]},
         ],
         "assertions": [{"id": "F02-A", "statement": "The log records the date and reports defects.",
                         "supporting_passage_ids": [ids["Inspection log"]]}]},
    ]
    dataset = config.out / "questions.jsonl"
    dataset.write_text("".join(json.dumps(item) + "\n" for item in questions), encoding="utf-8")
    result = run(database, vectors, dataset, config.out / "evaluation", MODES, limit=2)
    print(json.dumps({"corpus": corpus, "dense": dense, "graph": graph, "evaluation": result}, indent=2))


if __name__ == "__main__":
    main()

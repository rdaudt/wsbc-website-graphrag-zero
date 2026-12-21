"""Map curated questions to known HTML passages without using a retrieval ranking."""
import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import urldefrag, urljoin


SEMANTIC_ASSERTIONS = [
  "The overview identifies falls even from relatively low elevations as a source of serious injury.",
  "The overview lists loss of consciousness and asphyxiation as potential confined-space outcomes.",
  "The overview says older buildings may still contain asbestos because it was once widely used as a building material.",
  "The overview associates silica dust exposure with silicosis.",
  "The overview says excessive occupational noise can cause permanent damage.",
  "The overview describes heat stress as the body heating up faster than it can cool.",
  "The overview identifies hypothermia as a potential outcome of severe cold stress.",
  "The overview describes PPE as a last defence when eliminating hazards is not possible.",
  "The overview describes ergonomics as interactions between people and their physical and organizational environments.",
  "The overview identifies worker interaction with non-workers as a situation where violence may occur.",
  "The overview lists renovation and recycling among industries where lead may be found.",
  "The overview points readers to resources on choosing, setting up, and working safely from ladders.",
  "The overview indexes residential construction, renovation and demolition, and road construction resources.",
  "The overview lists log transportation and tree planting as forestry resource categories.",
  "The overview provides safety resource links for manufacturing workplaces."
]


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--index", type=Path, default=Path("data/snapshots/lexical.sqlite"))
    cli.add_argument("--output", type=Path, default=Path("data/eval/questions.jsonl"))
    args = cli.parse_args()
    authoring = json.loads(Path(__file__).with_name("authoring.json").read_text(encoding="utf-8"))
    items = []
    with closing(sqlite3.connect(args.index.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        pages = {title: (doc, url, json.loads(links)) for doc, title, url, links in db.execute(
            "SELECT id,title,url,links FROM documents ORDER BY id"
        ) if title in {row[0] for row in authoring}}
        by_url = {url: (doc, title) for doc, title, url in db.execute("SELECT id,title,url FROM documents")}

        def passage(doc):
            return db.execute(
                "SELECT id FROM passages WHERE document_id=? ORDER BY start,id LIMIT 1", (doc,)
            ).fetchone()[0]

        for i, (title, semantic, linked_title, linked_query, broad_titles, broad_query) in enumerate(authoring):
            doc, url, links = pages[title]
            base = passage(doc)
            targets = [by_url[key][0] for link in links
                       if (key := urldefrag(urljoin(url, link)).url) in by_url
                       and by_url[key][1] == linked_title]
            if len(set(targets)) != 1:
                raise ValueError(f"Expected one verified {linked_title} link on {title}")
            categories = [
                ("exact", title, [(title, base)]),
                ("semantic", semantic, [(title, base)]),
                ("linked", linked_query, [(title, base), (linked_title, passage(targets[0]))]),
                ("broad", broad_query, [(name, passage(pages[name][0])) for name in [title, *broad_titles]]),
            ]
            for category, question, groups in categories:
                items.append({
                    "query_id": f"{category}-{i+1:02}",
                    "class": category, "question": question,
                    "gold_passage_ids": list(dict.fromkeys(pid for _, pid in groups)),
                    "gold_topics": [{"label": label, "supporting_passage_ids": [pid]} for label, pid in groups],
                    "assertions": [{"id": f"semantic-{i+1:02}-A", "statement": SEMANTIC_ASSERTIONS[i],
                                    "supporting_passage_ids": [base]}] if category == "semantic" else [],
                    "expected_coverage": "sufficient",
                    "split": "holdout" if i % 3 == 2 else "dev",
                    "review_status": "provisional; candidate passage judgments require review",
                })
        for i, question in enumerate((
            "What is the complete text of a PDF that is only linked from the supplied HTML?",
            "What was the weather in Vancouver yesterday?",
            "What is the publication number of the Martian warehouse safety regulation?",
        ), 1):
            items.append({
                "query_id": f"out-of-scope-{i:02}", "class": "out_of_scope", "question": question,
                "gold_passage_ids": [], "assertions": [], "expected_coverage": "insufficient",
                "split": "holdout", "review_status": "provisional",
            })
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("".join(json.dumps(row) + "\n" for row in items), encoding="utf-8")
    print(f"Wrote {len(items)} provisional questions to {args.output}")


if __name__ == "__main__":
    main()

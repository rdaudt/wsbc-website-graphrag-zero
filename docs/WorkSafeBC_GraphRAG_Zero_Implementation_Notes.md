# Implementation decisions and verification

## Offline scope

The crawler manifest accounts for 2,003 local HTML files. The first corpus build classified 1,841 records as eligible, held 41 possible PDF wrappers for review and excluded 39 clear wrappers, 76 utility pages and six records without extractable main text. Content deduplication produced 1,736 canonical documents, 105 aliases and 17,685 passages. The earlier crawl audit is used conservatively when its wrapper flag conflicts with the current classifier.

Corpus text, sections, anchors, offsets and links are derived from the saved HTML. Ontology-era exports are omitted. The current type facet uses document-level HTML and URL structure. It does not assign section-level regulatory categories.

## Implementation differences

- The CLI offers separate lexical, dense and graph build commands so the lexical baseline runs without a model. The refresh command combines the stages and publishes after successful completion.
- The initial Python modules group small related capabilities in one file. Semantic and structural edge artifacts are typed JSONL files instead of Parquet or a shared edge table.
- Dense row IDs and topic membership are stored next to the vector arrays. Topic selection uses relevance floors and depth-bounded Leiden communities. Structural expansion follows explicit document-level links to published pages or verified section anchors. Explicit singular references to a section of the OHS Regulation resolve when the identifier is unique in the stored regulation family. Section-origin hyperlink attribution and semantic-neighbor traversal are outside the verified slice.
- Passage segmentation and the shared context limit currently count words. The embedding adapter windows long formatted inputs using the pinned tokenizer. Claim-level answer support requires independent review.
- Answer generation uses an isolated OpenAI adapter enabled by configuration. Citation handles are checked mechanically. A provider-backed answer and independent claim grounding were not tested in the smoke run.

## Measurements

The deterministic retrieval fixture exercises all five modes and distinguishes linked evidence from semantic retrieval. The three-document real-model fixture exported per-query and aggregate metrics for all five modes with zero generative calls. It is a pipeline smoke test with two questions. A separate deterministic regression test verifies that topic-guided retrieval covers two fixture themes under a two-passage budget where hybrid returns one theme.

A 63-query provisional corpus dataset is generated from curated prompts and verified source mappings. The lexical run produced CSV, JSON and Markdown under `data/eval/lexical-baseline`. The broad development subset had 0.033 topic recall, and all three out-of-scope examples triggered lexical evidence. The provisional mappings have not received independent domain review, and this result does not establish comparative graph improvement.

Run the full comparison only after the full dense and graph artifacts are published. Document the machine, snapshot and model fingerprints with any reported timings.

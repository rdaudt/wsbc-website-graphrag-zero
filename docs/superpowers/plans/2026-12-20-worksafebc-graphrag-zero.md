# WorkSafeBC GraphRAG Zero Implementation Plan

**Goal** — Deliver an offline HTML search POC and reproducible comparisons of baseline, topic-guided, and structure-guided retrieval.

**Architecture** — A Python CLI publishes validated SQLite and vector snapshots. FastAPI reads one snapshot per request and serves retrieval to an independent React interface. Explicit answer generation consumes previously retrieved evidence through a separate adapter.

**Stack** — Python 3.12, lxml, SQLite FTS5, Sentence Transformers, FAISS CPU, igraph/Leiden, FastAPI/Pydantic, React/TypeScript/Vite, pytest, and Playwright.

The [PRD](../../WorkSafeBC_GraphRAG_Zero_PRD.md) governs requirements. The [approved technical design](../../WorkSafeBC_GraphRAG_Zero_Design.md) governs implementation. Complete each milestone's exit check before moving forward. Start implementation only after approval of this plan.

## Constraints across all milestones

- Read only provided HTML under `data/raw` or synthetic regression fixtures. Never crawl, follow a resource download, fetch PDFs, or index wrapper content.
- Use `data/crawl_index.jsonl` for provenance and `excluded.jsonl` only for audit comparison. Omit `terms.json`, `quotes.jsonl`, and `pages.jsonl` from processing and evaluation.
- Every evidence ID resolves to normalized HTML text offsets, a raw file hash, and an original page URL with a verified anchor when available.
- Ingestion, graph construction, search, topic exploration, comparison, and default evaluation make zero generative requests. Explicit answers have one attempt. Offline generation or judging requires its own enablement.
- Use deterministic test embeddings only in fixtures. The application uses real embeddings and retrieval. Keep raw data, local models, snapshots, credentials and virtual environments out of source control.
- Run commands from the repository root unless indicated. Prefix shell commands with RTK. Record actual commands, results, data/model revisions, and design deviations in the README or benchmark report.

## Milestone 1 — Offline audit, ingestion and lexical baseline

**FR-01–03, FR-08 foundation.** Create `.gitignore`, `pyproject.toml`, `README.md`, `configs/default.yaml`, `backend/app/cli.py`, `backend/app/corpus/{manifest,audit,parser,passages}.py`, `backend/app/storage/{schema.sql,snapshot.py}`, `backend/app/retrieval/lexical.py`, and `backend/tests/test_ingestion.py` with fixtures under `backend/tests/fixtures/`.

- [ ] Create the environment with `rtk proxy py -3.12 -m venv .venv`. Use `.venv/Scripts/python.exe` directly, verify its version and SQLite FTS5 support, and document activation as optional. Install the editable package and test dependencies using a checked-in dependency lock once versions are verified on Windows. Keep model acquisition a separate documented setup step.
- [ ] Adapt crawler JSONL to normalized records, validate hosts and file containment, flag conflicting mappings and unlisted files, and audit without loading a model. Preserve meaningful query parameters and download timestamps. Record legacy audit disagreements.
- [ ] Parse offline with network loading disabled. Remove utility screens and PDF wrappers including observed POST-download templates. Preserve ordinary PDF links as metadata. Extract template-specific main text, breadcrumb metadata, numbered sections, lists, tables and original anchors. Quarantine ambiguous wrappers. Deduplicate cleaned text while retaining source aliases and actual anchor mappings.
- [ ] Persist normalized text, stable UUIDs, raw and content hashes, section paths and offsets. Add identifier/title exact matches and FTS5 BM25 with safely encoded query terms. Return typed evidence and document grouping with budget enforcement.
- [ ] Exercise fixtures for PDF bytes, wrapper frames/redirects/forms, ordinary PDF links, absent files, escaping paths, duplicate pages, ambiguous anchors, and shared legal identifiers. Assert that each passage round-trips through its stored offsets and exact lookup ranks the intended fixture first.
- [ ] Run `rtk proxy .venv/Scripts/python.exe -m pytest backend/tests/test_ingestion.py` and `rtk proxy .venv/Scripts/python.exe -m app.cli audit --manifest data/crawl_index.jsonl --root data --html-root data/raw`. Pass when fixtures are green and all 2,003 mapped files receive an auditable outcome. Review examples of each exclusion and fallback before indexing the full corpus.

## Milestone 2 — Dense and hybrid baselines

**FR-03, FR-07–08.** Create `backend/app/embeddings/{provider,cache,index}.py`, `backend/app/retrieval/{engine,budget}.py`, and `backend/tests/test_baselines.py`. Extend CLI and snapshot publication.

- [ ] Implement the provider contract from design §5.1, pin the BGE revision, and record tokenizer and input format. Apply provider-aware passage budgets and query formatting. L2-normalize embeddings, reject invalid rows, and cache by model revision and formatted input hash.
- [ ] Build exact FAISS inner-product search with a deterministic row map. Implement lexical, vector, and reciprocal-rank-fused hybrid modes with reserved exact hits, eligible-only results, page grouping, hard passage/token/candidate limits, and timed traces.
- [ ] Validate snapshot artifacts before publication. Use deterministic fixtures to verify row-map integrity, cache invalidation, filter behavior, rank differences between modes, limits and zero generation.
- [ ] Run `rtk proxy .venv/Scripts/python.exe -m pytest backend/tests/test_ingestion.py backend/tests/test_baselines.py`. Run a clean fixture build with `app.cli build --config configs/fixture.yaml`, then `app.cli search --query "fall protection" --mode hybrid` using the same Python prefix. Smoke-test the real local model, record initial full-corpus passage count and warm/cold baseline timings, and freeze baseline settings before tuning graph parameters.

## Milestone 3 — Semantic passage graph

**FR-04.** Create `backend/app/graphs/semantic.py` and `backend/tests/test_semantic_graph.py`.

- [ ] Build batched top-k cosine edges over current vectors. Exclude self edges, apply the configured threshold, deduplicate undirected pairs using maximum weight, and persist typed edges and build parameters. Keep isolates and expose degree, components and density. Avoid allocating a full similarity matrix.
- [ ] Run `rtk proxy .venv/Scripts/python.exe -m pytest backend/tests/test_semantic_graph.py`. Verify deterministic tie handling, expected weighted edges and isolates on a small vector fixture, valid endpoints, and effective build limits. Measure actual graph build time and size on the corpus.

## Milestone 4 — Hierarchical topic communities

**FR-05.** Create `backend/app/graphs/{communities,labels}.py` and `backend/tests/test_communities.py`.

- [ ] Apply weighted Leiden with a fixed seed and bounded recursion on induced subgraphs. Persist parentage, membership, normalized centroids, cohesion, deterministic TF-IDF labels and representative ranks. Keep singleton coverage and handle degenerate centroids deterministically.
- [ ] Run `rtk proxy .venv/Scripts/python.exe -m pytest backend/tests/test_communities.py`. Verify acyclicity, complete leaf coverage, repeatable memberships and labels, representative ordering, and normalized centroids.

## Milestone 5 — Zero-inspired retrieval

**FR-07–08, FR-10.** Create `backend/app/retrieval/topics.py` and `backend/tests/test_zero.py`.

- [ ] Use query-to-centroid similarity and seed support to rank eligible leaf topics. Add relevant member passages with bounded quotas and relevance floors. Reserve exact hits, then select representative evidence with diversity-aware scoring and deduplication under the shared evidence budget. Expose topic selection and evidence reasons. Keep semantic-neighbor expansion disabled by default and available as a separate ablation.
- [ ] Run `rtk proxy .venv/Scripts/python.exe -m pytest backend/tests/test_zero.py`. Demonstrate a fixture where topic sampling adds relevant coverage over hybrid. Verify exact order, filters, relevance floors, candidate caps, deduplication and zero generation.

## Milestone 6 — Structural graph augmentation

**FR-06–08, FR-10.** Create `backend/app/graphs/structural.py`, `backend/app/retrieval/traversal.py`, and `backend/tests/test_structural.py`.

- [ ] Build typed containment, adjacency, hyperlink and explicit-reference edges from included HTML only. Resolve relative URLs, actual fragment IDs, aliases and unambiguous same-family identifiers. Preserve excluded, external, missing and ambiguous observations without adding retrievable nodes. Retain source and resolution provenance.
- [ ] Implement `zero_structure` with bounded traversal from eligible seeds before final sampling. Record edge direction and path, enforce filters and revisit limits, and compare all five modes on one snapshot.
- [ ] Run `rtk proxy .venv/Scripts/python.exe -m pytest backend/tests/test_structural.py`. Verify same-page and cross-page targets, ambiguous references, suppression of repeated navigation links, hop and fan-out limits, and an expected linked-evidence gain on the fixture.

## Milestone 7 — Search service, interface and answers

**FR-08–11, FR-13.** Create `backend/app/api/{main,models,search}.py`, `backend/app/answers/{service,provider}.py`, `frontend/src/{App,Search,Diagnostics,Answer}.tsx`, `backend/tests/test_api.py`, and `frontend/tests/search.spec.ts`.

- [ ] Serve health, diagnostics, filters, search, document sections and answers under `/api/v1`. Validate input and cap expensive requests. Keep answer evidence in a bounded TTL cache keyed by opaque search ID and snapshot. Render grouped results, source anchors, dynamic facets, mode selector, retrieval paths and accessible loading, empty and error states. Display the independent HTML-only scope notice.
- [ ] Implement explicit answer generation with an opt-in provider, server-resolved passages, bounded context, a single request with retries disabled, and structured citation validation. Return deterministic insufficient-evidence or disabled responses when appropriate. Reject unknown or inconsistent handles and surface coverage limits.
- [ ] Run `rtk proxy .venv/Scripts/python.exe -m pytest backend/tests/test_api.py`. From `frontend/`, run `rtk npm.cmd run build` and `rtk proxy npx.cmd playwright test`. Verify real fixture indexing through browser search without generation credentials, keyboard access, working provenance, zero routine generation and one-call/invalid-citation behavior with a test transport. Exercise a configured real answer provider only if explicitly enabled.

## Milestone 8 — Reproducible evaluation

**FR-12.** Create `backend/app/evaluation/{dataset,metrics,runner,report}.py`, `backend/tests/test_evaluation.py`, `backend/tests/fixtures/questions.jsonl`, and local `data/eval/questions.jsonl`. Extend CLI with `eval`. Document the run and its findings.

- [ ] Prepare at least 60 manually reviewed corpus questions across exact, semantic, linked and broad classes plus separate out-of-scope cases. Record dev/holdout assignments, gold passage IDs, reviewer topic groups and assertion support. Check every ID against the frozen snapshot. Track domain-review status for compliance-sensitive questions separately.
- [ ] Freeze the snapshot, model, configs, budgets, filters and seed. Tune on dev only. Compare all five modes and semantic-neighbor ablation. Export per-query JSON/CSV and Markdown summaries with Hit@1/MRR, precision/recall/nDCG, relevant-topic and assertion coverage, redundancy, unsupported-query behavior, warm/cold p50/p95 and model usage. Record hardware, storage and measured costs where available. Optional offline generation/judging is separately enabled, metered and cached.
- [ ] Run `rtk proxy .venv/Scripts/python.exe -m pytest backend/tests/test_evaluation.py` and `rtk proxy .venv/Scripts/python.exe -m app.cli eval --questions data/eval/questions.jsonl --modes lexical,vector,hybrid,zero,zero_structure`. Run fixture evaluation first. Report holdout outcomes and failure examples, including whether exact ranks hold and broad/linked coverage improves. Record actual latency against the suggested warm p95 target of two seconds.

## Milestone 9 — Research views, refresh and final verification

**FR-14–17.** Create `backend/app/api/{topics,graph,experiments}.py`, `frontend/src/{Topics,Graph,Compare}.tsx`, and `backend/tests/test_refresh.py`. Extend the snapshot manager and CLI.

- [ ] Expose the topic tree, representatives, related topics and linked pages. Add bounded typed graph neighborhoods with an accessible table and side-by-side mode comparison with shared evidence budgets and traces. Keep all exploration and comparison generation-free.
- [ ] Detect added, changed and deleted inputs by content hash. Reuse unchanged embeddings and rebuild dependent indexes and graphs in staging. Validate referential integrity before atomic publication. Preserve reader isolation and retained-snapshot rollback.
- [ ] Run `rtk proxy .venv/Scripts/python.exe -m pytest backend/tests` and run the browser suite from `frontend/`. Test cache reuse, stale artifact removal, failed build isolation, rollback, graph bounds and mode comparison. Run the documented clean-checkout fixture build, search and benchmark smoke commands. Confirm the README includes setup, model download, corpus audit, full and fixture build, API/frontend startup, tests, evaluation, refresh, limitations and design deviations.

FR-18 remains optional under the PRD. The semantic-neighbor ablation is included for the required experimental comparison. Other optional algorithms and export formats stay outside these milestones.

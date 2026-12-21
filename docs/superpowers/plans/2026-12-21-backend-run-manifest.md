# Backend Run Manifest Implementation Plan

> **For agentic workers:** Use the executing-plans or subagent-driven-development skill to work through the checkpoints.

**Goal** — Trace any served passage and published benchmark back to the run, exact backend inputs, build decisions, and verified artifacts that produced it.

**Architecture** — Keep the crawler manifest as acquisition input. Give each backend run a versioned summary, an append-only event journal, and a fingerprinted artifact inventory. Publish immutable search snapshots through one atomic active pointer so requests, refreshes, and rollbacks have unambiguous lineage.

**Stack** — Existing Python 3.12, SQLite, FAISS, FastAPI and pytest. Versioned JSON and JSONL records with SHA-256 fingerprints. Keep the initial implementation local and Git-version the schema and code.

## Global constraints

- Only the separate crawl command can acquire website HTML. Rebuild and replay use frozen inputs. Preserve the approved crawl scope and HTML-only evidence policy.
- Indexing, graph construction, routine search, and default evaluation make zero generative calls. An explicitly requested answer is a separate event with a usage count.
- Record only allowlisted configuration and failure fields. Omit credentials, environment dumps, crawler contact details, raw user queries, and answer text from default logs. Keep local artifacts ignored by Git.
- Do not change ranking, audit classification, evidence budgets, or model settings as part of this work. Differences in ranking are regression failures.
- A checksum proves consistency against a trusted manifest. For independent tamper evidence, export finalized manifests and digests to a separately controlled, write-once or append-only destination. Local records alone do not establish who wrote them or prevent coordinated replacement.

## Records and identities

| Record | What it establishes |
|---|---|
| `data/runs/<run_id>/manifest.json` | Schema version, run kind, run status, UTC timestamps, code/environment fingerprints, upstream references, stage summaries, artifact inventory, and publication result. A run ID identifies an execution attempt. |
| `data/runs/<run_id>/events.jsonl` | Ordered start, finish, skip, failure, recovery, and publication events with a sequence, UTC time, stage/attempt ID, sanitized reason code, metrics, and upstream/output references. |
| `data/runs/<run_id>/corpus.jsonl` | Per-source URL, relative raw path, fetch metadata where known, byte size, SHA-256, audit outcome and reason, canonical document ID, and alias resolution. Unmapped or excluded inputs retain their provenance and reason. This file references raw bytes. Retain the frozen bytes separately for replay. |
| `data/snapshots/releases/<release_id>/snapshot.json` | The producing run ID, current SQLite digest, exact inventory of serving artifacts and their digests, immutable configuration fingerprint, and retained input references. The release ID covers the whole serving artifact set. The current SQLite digest remains a distinct compatibility identifier. |
| `data/snapshots/active.json` | One committed release ID plus its publication or rollback event ID. The history records previous and new release IDs, the reason, and the actor or automation identity when available. |

Use RFC 3339 UTC times, monotonic elapsed time, relative paths bounded by an approved input or output root, and deterministic JSON serialization for fingerprints. Use distinct fields for supplied values, observed values, and unknown values. Externally acquired historical inputs can have verified file hashes even when original execution metadata is unavailable.

## Milestone 1 — Run records, recovery, and verification

**Files** — Create `backend/app/run_manifest.py`, `docs/schemas/backend-run-manifest-v1.json`, and `backend/tests/test_run_manifest.py`.

- [ ] Define `RunRecorder.start(kind, effective_config, parents)`, `record_event(stage, state, details)`, `register_file(role, path)`, and `finish(status)`. Define run states `running`, `succeeded`, `failed`, `interrupted`; stage states include `skipped`. Record stage order, UTC start/end, monotonic duration, and stable error code. Write journal events before updating the atomic summary. A stage may have multiple explicitly numbered attempts.
- [ ] Commit summaries with a temporary file and same-directory replace. Enforce one writer per run directory. Specify lock recovery, journal replay if the summary is stale, detection of a torn final line, and explicit recovery of an abandoned running attempt. Retain failed attempts and never turn an interrupted attempt into a claimed success.
- [ ] Record Git commit, tracked dirty diff fingerprint and untracked execution-relevant files. For strict replay, require clean source or retain a code snapshot; otherwise mark exact code replay unavailable. Capture installed package versions, Python/OS/architecture, model identity and execution settings through an allowlist. Hash files incrementally and record sizes. Reject path escapes and unexpected symlinks.
- [ ] Test the success, exception, interruption, stale summary, invalid sequence, duplicate writer, secret redaction, and changed/missing artifact paths. Run `rtk proxy .venv/Scripts/python.exe -B -m pytest backend/tests/test_run_manifest.py`. Expected result is a verified inventory for a complete fixture and explicit failures for altered artifacts or incomplete runs.

## Milestone 2 — Crawl and corpus lineage

**Files** — Modify `backend/app/crawl.py`, `backend/app/corpus.py`, `backend/app/index.py`, and `backend/app/cli.py`. Add `backend/tests/test_corpus_lineage.py`.

- [ ] Record crawl scope, seed/sitemap settings, limits, start/end times, outcomes, safe final URLs and redirects where observed, and distinct events for skipped, failed, and saved URLs. Associate resumed attempts through a stable crawl ID and parent run link. Distinguish an intentionally bounded crawl from an exhausted frontier. Keep the existing crawler JSONL format consumable by the offline audit.
- [ ] Freeze the input manifest and any exclusion comparison input. Inventory every mapped source by bytes and raw path, including excluded and duplicate pages. Record the current classifier outcome, quarantine reasons, alias-to-canonical mappings, and missing or unlisted input outcomes. Persist per-file records in `corpus.jsonl`, with counts that reconcile to the audit stage. Classify and fingerprint the same byte sequence, or fail the build if an input changes.
- [ ] Preserve the provenance chain from a passage ID through document and section IDs to a source row, original URL and anchor, exact extracted text offset and raw HTML digest. Reference source provenance for semantic and explicit edges without duplicating excerpt contents in the journal.
- [ ] Test a synthetic crawl that stops and resumes, followed by ingestion of an included page, alias, invalid mapping, and excluded wrapper. Run `rtk proxy .venv/Scripts/python.exe -B -m pytest backend/tests/test_crawl.py backend/tests/test_ingestion.py backend/tests/test_corpus_lineage.py`. The audit totals must reconcile and each selected passage must round-trip to its stored normalized text and raw source.

## Milestone 3 — Build orchestration and atomic publication

**Files** — Create `backend/app/pipeline.py` and `backend/app/releases.py`. Modify `backend/app/cli.py`, `backend/app/refresh.py`, `backend/app/dense.py`, and `backend/app/graph.py`. Add `backend/tests/test_release_publication.py`.

- [ ] Add `app.cli run --manifest ... --root ... --html-root ...` to orchestrate audit, lexical build, embeddings, graphs, validation, optional evaluation, and explicit publication. Acquisition remains separate and links to the run through the crawl ID or input digests. Existing standalone commands record their own run IDs and dependencies. A run without `--publish` leaves the active release in place.
- [ ] Record effective chunking, tokenizer and model revision, cache hits and misses, vector dimensions and row-map verification, graph and Leiden settings, edge counts, software versions, stage timings, and requested/observed model usage. Record inherited artifact digests on retries or reuse. Verify referential integrity, required files, exclusions, normalized spans, and vector/graph mappings before marking a release ready.
- [ ] Stage complete releases on the same filesystem as the release root. Use immutable release directories and a single replace of `active.json` under a publication lock. Record publication intent and completion. If a process exits after pointer replacement and before completion logging, reconcile the journal against the pointer and verified target. Rollback validates and repoints to a retained release, preserving prior history.
- [ ] Maintain compatibility for existing local indexes with legacy paths. Record them as legacy and report missing lineage. Adopt a legacy release only through an explicit import that verifies available files and marks unknown historical fields. A request retains a consistent release even if publication happens during that request.
- [ ] Test successful publication, failure at each boundary, stale-pointer promotion prevention, concurrent publishers, tampered artifacts, rollback, and compatibility with the existing fixture. Run `rtk proxy .venv/Scripts/python.exe -B -m pytest backend/tests/test_release_publication.py backend/tests/test_retrieval.py`. A failed or dry run must leave the active release unchanged.

## Milestone 4 — Evaluation, serving provenance, and verification workflow

**Files** — Modify `backend/app/evaluation.py`, `backend/app/api.py`, `backend/app/cli.py`, `backend/eval/run_fixture.py`, `README.md`, and `docs/WorkSafeBC_GraphRAG_Zero_Design.md`. Add `backend/tests/test_run_traceability.py`.

- [ ] Link every evaluation to one exact release and a fingerprinted question dataset. Record review status, modes/ablations, filters, evidence budgets, runtime and warmup settings, and report digests. Evaluation failures retain their run history and never claim a valid report. Capture per-query results only for approved offline benchmark datasets.
- [ ] Return `release_id`, `build_run_id`, and request correlation ID in status and search/compare responses. Keep search scoped to one release. Tie answer evidence lookup to the search request/release and record generation usage and citation-validation outcome without storing user text. Make the default diagnostic summary safe to expose; keep journals and full provenance inventory operator-local.
- [ ] Add `app.cli runs show RUN_ID` and `app.cli runs verify RUN_ID`. Verification checks schema, event continuity, upstream references, expected files, byte digests, release linkage and optional replay prerequisites. Invalid or missing evidence yields a nonzero exit with an explicit reason. Add a documented audit export containing the finalized records and inventory, with an optional operator-managed external digest checkpoint.
- [ ] Document the retention set for reproducibility: frozen raw HTML and mapping, overrides, code revision or archived working tree, dependency lock and model, immutable published artifacts, benchmark data, and event records. Distinguish artifact verification from rerun equivalence, including timing and floating-point variation.
- [ ] Run `rtk proxy .venv/Scripts/python.exe -B -m pytest` and the checked-in fixture runner. The integration test must trace a graph-guided hit back to its released build, audit decision, raw file and offsets. Verify that benchmark output uses the same release. Inject an interrupted build, a modified artifact, and a rollback; inspect the resulting journal and exit status. Confirm the five mode rankings remain stable against the deterministic fixture.

## Release gate

On a clean checkout with fixture inputs, an operator can build and publish without a live crawl, inspect the active release, verify its files, trace a result to its source bytes, and locate the matching benchmark run. Resume and rollback have visible lineage, failed publication preserves the previous release, and an altered artifact is detected. No live corpus rebuild or publication is needed to validate the implementation on fixtures.

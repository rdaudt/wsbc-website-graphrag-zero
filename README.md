# WorkSafeBC GraphRAG Zero Search

Experimental offline search over supplied WorkSafeBC HTML. This is an independent research prototype. Coverage excludes PDFs, PDF wrappers and utility pages.

## Windows setup

Run from the repository root in PowerShell.

```powershell
rtk proxy py -3.12 -m venv .venv
rtk proxy .venv/Scripts/python.exe -m pip install -r requirements-dev.txt
rtk proxy .venv/Scripts/python.exe -m pip install --no-build-isolation --no-deps -e .
rtk proxy .venv/Scripts/python.exe -m pytest
```

Place the supplied HTML under `data/raw` with its URL mapping in `data/crawl_index.jsonl`.

```powershell
rtk proxy .venv/Scripts/python.exe -m app.cli audit --details
rtk proxy .venv/Scripts/python.exe -m app.cli build
rtk proxy .venv/Scripts/python.exe -m app.cli search --query "fall protection" --limit 5
```

The audit compares prior exclusions with fresh HTML classification. Pages flagged as wrappers by the previous crawl that the current parser would include are held for review.

The first build command publishes a lexical SQLite index with exact title and section matching and FTS5 BM25. It requires no model or API credential. The shared evidence budget is measured in words. The embedding adapter separately windows long model inputs using the model tokenizer.

## Graph explorer

The application has a **Graph explorer** section for the full passage graph. It shows the passage graph from the active tracked release, with saved community-aware positions. Search-attached **Retrieval graph** stays in Search and shows the passages and communities involved in that query. The two views answer different questions and remain separate.

Install the frontend packages before creating a tracked release. The release pipeline runs the local TypeScript layout script after building the semantic and structural graph artifacts, then stores the finished `graph_map.json` in that immutable release. The browser never computes a force layout. For an existing legacy dense snapshot, create the map without rereading HTML or rebuilding embeddings:

```powershell
rtk proxy .venv/Scripts/python.exe -B -m app.cli build-graph-map
```

The legacy map is stored under the dense snapshot's database digest. Before serving it, the API checks both that digest and a fingerprint of the graph artifacts used to build the map. To create a new fully tracked release from the corpus, use `app.cli run --publish`.

The map is passage-centered. It displays semantic similarity, adjacent passage, and resolved HTML hyperlink relationships. Document and section containment records and unresolved link observations remain available in the source graph artifacts but are not drawn as passage edges. Use the search field, community selector, and relationship layer checkboxes to narrow the map. Selecting a passage shows its source excerpt and link.

On the local 17,685-passage snapshot, the map contains 211,536 edges (185,969 semantic, 15,949 adjacent-passage, and 9,618 resolved hyperlinks). The saved JSON is about 36.3 MB and transferred at about 8.7 MB with gzip in a local API smoke check.

## Local browser setup

From `frontend/`, install the pinned Sigma.js and graph layout dependencies:

```powershell
rtk npm.cmd ci
rtk npm.cmd run build
```

These frontend packages are also required when `app.cli run` or `app.cli build-graph-map` computes layout, because the pipeline invokes the local ForceAtlas2 script.

## Local embedding and graph setup

Install the pinned full environment after creating the virtual environment.

```powershell
rtk proxy .venv/Scripts/python.exe -m pip install -r requirements-full.txt
rtk proxy .venv/Scripts/python.exe -B -m app.cli setup-model
rtk proxy .venv/Scripts/python.exe -B -m app.cli build-dense
rtk proxy .venv/Scripts/python.exe -B -m app.cli build-graph
rtk proxy .venv/Scripts/python.exe -B -m app.cli search --mode zero_structure --query "fall protection"
```

Model setup downloads pinned BGE weights. The build and query commands load local weights. Passage embeddings are cached at `data/cache/embeddings.sqlite`. Dense and graph artifacts are stored in `data/snapshots/dense/<lexical-database-digest>/`. A cancelled dense build can reuse committed cached batches. The reference deployment uses CPU inference. No search path calls a generative model.

## Acquire a fresh corpus

Crawling is an explicit setup step. Open PowerShell in the project root after creating the Python environment. Set `WSBC_CRAWL_CONTACT` to your crawler contact email before running:

```powershell
rtk proxy .venv/Scripts/python.exe -B -m app.crawl --output data/fresh-crawl --limit 50
rtk proxy .venv/Scripts/python.exe -B -m app.crawl --output data/fresh-crawl --limit 2000 --resume
rtk proxy .venv/Scripts/python.exe -B -m app.cli audit --root data/fresh-crawl --html-root data/fresh-crawl/raw --manifest data/fresh-crawl/crawl_index.jsonl
rtk proxy .venv/Scripts/python.exe -B -m app.cli refresh --root data/fresh-crawl --html-root data/fresh-crawl/raw --manifest data/fresh-crawl/crawl_index.jsonl
```

The second crawl command allows up to 2,000 additional pages. Use a different empty directory for a new crawl. The crawler obeys robots rules, throttles requests and follows scoped HTTPS HTML URLs under `/en/`. It skips the separate legacy `/resources/` pass. Substantive HTML pages under `/en/resources/` remain eligible after the offline audit. Install the full dependencies and run `setup-model` before `refresh`. Run fixture tests without network access.

## Files used for retrieval

| Local file or directory | Role |
|---|---|
| `data/crawl_index.jsonl` and `data/raw/` | Build inputs. The manifest maps original URLs to downloaded HTML. Live search reads the published index. |
| `data/snapshots/lexical.sqlite` | Runtime store for every mode. It holds passage text, source URLs, section anchors and offsets, observed HTML links, and the FTS5 keyword index. |
| `data/snapshots/dense/<database-digest>/passages.faiss`, `vector_ids.jsonl`, and `model.json` | Semantic and hybrid search use the FAISS index, its passage ID map, and the model fingerprint. The graph-guided modes use these as well. |
| `vectors.npy`, `topics.json`, and `topic_vectors.npy` in the same snapshot directory | The topic-guided modes read passage vectors, topic memberships, and topic centroids to select and diversify results. |
| `semantic_edges.jsonl` and `structural_edges.jsonl` in the same snapshot directory | Graph artifacts for diagnostics and research. The semantic-neighbor ablation also reads semantic edges. Link-guided search resolves observed HTML links and section references from SQLite. |
| `data/cache/embeddings.sqlite` | Build and refresh cache for passage embeddings. |
| Local Hugging Face model cache | Pinned BGE weights used to embed passages at build time and queries in dense modes. Set up once with `app.cli setup-model`. |

Git tracks the application, documentation, dependency locks, and small synthetic test fixtures. The `.venv/` and `data/` trees, frontend dependencies, and frontend build output are ignored. A clone can run the synthetic fixture after setup. Rebuilding the full corpus index requires the separately supplied HTML and manifest.

## Browser interface

After setting up the frontend and building a graph map, from the repository root run `rtk proxy .venv/Scripts/python.exe -m uvicorn app.api:app --host 127.0.0.1 --port 8000`. Open `http://127.0.0.1:8000`. Choose Keyword if only the lexical index is available. The answer action is disabled unless both `OPENAI_API_KEY` and `WSBC_ANSWER_MODEL` are set. Enabling answers permits a single provider request containing the selected HTML excerpts per explicit action.

If your answer settings are in a local `.env` file, install `python-dotenv` with `rtk proxy .venv/Scripts/python.exe -m pip install python-dotenv` and append `--env-file .env` to the server command.

## Capture a public search answer

For the live comparison pilot, use the local Chrome extension with your regular Chrome profile.

1. Build the frontend and start the app at `http://127.0.0.1:8000` using the commands above.
2. In Chrome, open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked**, and select this repo's `chrome-extension` directory.
3. Ask a public-information question in [WorkSafeBC AI Website Search](https://aiwebsitesearch.online.worksafebc.com/Chat). Once the response finishes, click **Capture WorkSafeBC answer** in Chrome's Extensions menu.
4. In the new comparison tab, click **Generate GraphRAG Zero answer**. Review both answers and their sources, then optionally rate the comparison and add a note.

The capture and review stay in that comparison tab. Reloading or closing it clears the review. The extension reads the latest completed reply only when invoked on the WorkSafeBC chat tab.

### Standalone Playwright CLI

For the stakeholder comparison pilot, the local Playwright CLI submits one question to WorkSafeBC's public AI search and prints the answer and source links as JSON. From the repository root, install the optional dependency and its browser, then run the CLI.

```powershell
rtk proxy .venv/Scripts/python.exe -m pip install playwright
rtk proxy .venv/Scripts/python.exe -m playwright install chromium
rtk proxy .venv/Scripts/python.exe -m app.public_search "As an employer, when do I need to report an injury?"
```

Review the terms and complete any challenge in the visible browser window. The CLI submits the question when the form is ready. Use public-information questions without personal or claim details. Successful captures go to stdout. Browser instructions and failure messages go to stderr, and a failed capture exits with a nonzero status. Use `--timeout` to adjust the wait per browser step in seconds.

Pass `--manual-submit` to have the CLI fill the question and wait for you to click **Send** in the browser.

## Evaluation

Provide a JSONL file following the design schema and run:

```powershell
rtk proxy .venv/Scripts/python.exe -B -m app.cli eval --questions data/eval/questions.jsonl
```

The runner rejects stale passage IDs and exports CSV, JSON and Markdown. Useful comparisons require independent gold evidence review. The initial source-link expansion uses document-level observed hyperlinks and verified target anchors. It keeps inferred similarity edges separate. Text references to a specific OHS Regulation section resolve only when the stored identifier has a unique target within that regulation family.

The provisional dataset can be regenerated with `rtk proxy .venv/Scripts/python.exe -B backend/eval/prepare_questions.py`. It contains 60 in-scope and three out-of-scope queries. The mappings identify candidate evidence and require reviewer confirmation before interpreting the scores as a final comparison.

Use `app.cli refresh` with the same interpreter to build and validate replacement artifacts in staging, then publish the new database. Retained full snapshots can be restored with `app.cli rollback --snapshot SNAPSHOT_ID`.

## End-to-end fixture

With the full dependencies and local model installed, run `rtk proxy .venv/Scripts/python.exe -B backend/eval/run_fixture.py`. This builds three included HTML pages and one excluded wrapper, runs all five retrieval modes, and writes reports under `data/smoke/evaluation`.

See [implementation notes](docs/WorkSafeBC_GraphRAG_Zero_Implementation_Notes.md) for measured corpus results and open quality checks.

## Backend run manifests

Use the tracked release pipeline to record an end-to-end backend run. It reads a supplied HTML snapshot. The separate crawler records acquisition and resume attempts and links a newly crawled input directory to its manifest automatically.

```powershell
rtk proxy .venv/Scripts/python.exe -B -m app.cli run
rtk proxy .venv/Scripts/python.exe -B -m app.cli run --questions data/eval/questions.jsonl --publish
rtk proxy .venv/Scripts/python.exe -B -m app.cli runs show RUN_ID
rtk proxy .venv/Scripts/python.exe -B -m app.cli runs verify RUN_ID
rtk proxy .venv/Scripts/python.exe -B -m app.cli runs export RUN_ID --output data/audit/RUN_ID.json
rtk proxy .venv/Scripts/python.exe -B -m app.cli release-rollback RELEASE_ID
```

The first command builds and verifies a candidate while the active release stays in place. The second also evaluates and publishes. Use `--manifest`, `--root`, and `--html-root` for a different crawl directory. Use `--snapshots`, `--runs`, and `--cache` for an isolated test. Set up the local embedding model beforehand. Existing standalone commands still support the legacy artifacts; use `run --publish` and `release-rollback` for tracked releases.

Find the run summary, journal, input copies, per-source audit decisions, and optional benchmark reports under `data/runs/<run_id>/`. For a linked crawl, each captured file is checked against its acquisition checksum. A known mismatch blocks publication. Historical sources with no unambiguous receipt are marked unverified in the lineage. Search and comparison responses expose the release and build-run IDs. For a passage, look up its source URL and document ID in that run's `corpus.jsonl`. The record references the frozen bytes; its section and offsets refer to normalized text stored in the release's SQLite database. Each release under `data/snapshots/releases/` has one inventory for the SQLite, vector, and graph files. The active pointer changes only after validation. For older indexes the API reports legacy lineage.

If an interrupted run still shows as running after its writer exits, use `app.cli runs recover RUN_ID` to preserve a torn journal tail and record the interruption. The verifier returns an error for mismatched bytes or missing artifacts, including artifacts from a rollback target. Keep the frozen inputs, code revision, pinned model files, manifests, and releases to reproduce a build. Export the finalized audit records and retain their digests in separately controlled storage for an independent integrity check. Query and answer text and credentials are omitted from default audit records.

# Full Knowledge Graph Explorer Implementation Plan

> **For agentic workers:** Use the executing-plans skill to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a searchable, browsable Sigma.js view of the complete versioned passage graph while retaining every capability of the search-attached retrieval graph.

**Architecture:** During release construction, compute and validate a community-aware layout and save node coordinates beside the existing graph artifacts. Serve a full-graph data contract and graph search through the FastAPI service; add a separate Graph explorer tab that loads the selected release, uses Sigma/WebGL for the map, and offers accessible search, filters, details, and list navigation. Port the existing retrieval trace to the same rendering stack only after its behavior has parity, then remove Cytoscape when no imports remain.

**Tech Stack:** Python 3.12, FastAPI, SQLite, existing versioned release pipeline, React 19, TypeScript, Vite, Sigma.js 4.1.4, @react-sigma/core 6.0.0, @sigma/layer-webgl 4.0.1, Graphology 0.26.0, graphology-layout-forceatlas2 0.10.1, tsx, pytest, and the existing frontend build.

## Global Constraints

- Keep the full graph explorer in a separate tab or section from the current search results and retrieval trace.
- Preserve retrieval graph data, roles, context-only and trace modes, passage details, source links, neighbor expansion, and accessible list browsing.
- Do not change graph construction, similarity weights, Leiden community detection, or retrieval ranking as part of visualization work.
- Compute layout only during release construction; never run force layout in the browser.
- Store and serve layout data with the matching versioned release, not as an unversioned public asset.
- Validate graph IDs, edge endpoints, community assignments, and saved coordinates before publishing a release.
- Respect the app's offline HTML corpus scope; graph nodes and source details resolve only to indexed documents and passages.
- Follow the handoff's Sigma v4 API and tested package versions unless a compatibility check proves an update is necessary.
- Prefix shell commands with `rtk`; run commands from the repository root unless a task says otherwise.

---

## File Map

| File | Responsibility |
|---|---|
| `backend/app/graph_layout.py` | Convert active release artifacts to the graph-map node/edge contract, invoke the Node layout script, and validate the completed layout artifact. |
| `backend/app/pipeline.py` | Run layout generation after graph/community artifacts are built and validate output before publication. |
| `backend/app/cli.py` | Add `build-graph-map` for existing legacy dense snapshots so layout can be generated without rereading HTML or rebuilding embeddings. |
| `backend/app/api.py` | Expose release-bound graph-map data, bounded graph search, and node details; reject requests from a stale release. |
| `backend/tests/test_graph_layout.py` | Test coordinate generation, data mapping, stable release artifact shape, and invalid graph rejection. |
| `backend/tests/test_graph_api.py` | Test graph map/search response shapes, release binding, limits, and missing-index behavior. |
| `frontend/package.json` | Add pinned Sigma, React Sigma, Graphology and layout dependencies plus `tsx` and Node types for the build script. |
| `frontend/src/graphData.ts` | Define the frontend graph contract, Graphology conversion, community palette, and layout script helpers. |
| `frontend/src/layoutGraph.ts` | Isolate the offline ForceAtlas2 layout code from browser bundles. |
| `frontend/scripts/precompute-layout.ts` | Compute deterministic community-aware ForceAtlas2 coordinates for staged release graph data and write the completed map artifact. |
| `frontend/src/CommunityGraph.tsx` | Shared Sigma renderer, node/edge styling, community contours, and map event hooks. |
| `frontend/src/GraphExplorer.tsx` | Explorer search, community and edge filters, selected-node details, and accessible list navigation. |
| `frontend/src/RetrievalGraph.tsx` | Adapt the existing retrieval trace data and interactions to the shared Sigma renderer after explorer foundations exist. |
| `frontend/src/main.tsx` | Add top-level Search and Graph explorer navigation while preserving the current search flow and retrieval graph placement. |
| `frontend/src/style.css` | Add responsive explorer/map layout, side panel, controls, and light-theme styling consistent with the existing app. |
| `docs/WorkSafeBC_GraphRAG_Zero_Design.md` | Record the shipped graph explorer architecture and release artifact behavior after implementation. |

## Task 1: Define and Validate the Versioned Full-Graph Artifact

**Files:**
- Create: `backend/app/graph_layout.py`
- Modify: `backend/app/pipeline.py`
- Test: `backend/tests/test_graph_layout.py`

**Interfaces:**
- Produce `write_graph_map_input(database: Path, vector_directory: Path, output: Path) -> dict`, writing a normalized `graph_map.input.json` in the staged release and returning node, edge, and community counts.
- Produce `validate_graph_map(path: Path, known_passage_ids: set[str]) -> dict` that validates the layout script's completed `graph_map.json`.
- Each node record contains `id`, `label`, `node_type`, `community_id`, `community_label`, `x`, and `y`. Passage nodes are the initial map population. Community membership uses leaf topics for map color; parent topics remain navigation metadata.
- Each edge record contains `source`, `target`, `type`, and optional `weight`. Preserve semantic similarity and structural edge types distinctly.
- The layout script accepts input and output paths, computes positions, then writes `graph_map.json` with the same normalized node/edge shape plus x/y for every node.

- [ ] **Step 1: Add fixture tests for graph map normalization and validation.** Use small synthetic passage IDs, topic hierarchy, semantic edges, and structural edges; verify leaf community assignment, node/edge counts, type preservation, and rejection of a duplicate ID, unknown endpoint, absent community, and invalid coordinate.
- [ ] **Step 2: Run the focused test and confirm it fails because the module is absent.** Run `rtk proxy .venv/Scripts/python.exe -m pytest backend/tests/test_graph_layout.py -q`. Expected: collection or import failure for the unimplemented module.
- [ ] **Step 3: Implement graph artifact loading and normalized map input.** Read `topics.json`, `semantic_edges.jsonl`, and `structural_edges.jsonl`; build a deterministic community lookup from leaf memberships; label passage nodes from SQLite titles/sections; retain existing edge type and weights.
- [ ] **Step 4: Implement the Node layout script using the handoff's Graphology ForceAtlas2 approach.** Pack community starts into deterministic sunflower-spiral regions, give internal links weight 4 and cross-community links weight 0.05 for layout, run 300 ForceAtlas2 iterations, and write rounded x/y coordinates. Keep layout weights in layout-only attributes; preserve source edge weights in saved map records.
- [ ] **Step 5: Integrate layout after graph construction and before release validation.** In `run_pipeline`, write layout input, invoke `frontend/scripts/precompute-layout.ts` through the pinned local `tsx` executable, and validate output before the release can be published. Fail the staged release if Node exits nonzero or validation fails.
- [ ] **Step 5a: Support existing digest-addressed dense snapshots.** Add `app.cli build-graph-map`; store `graph_map.json` under `dense/<database-digest>/` and allow the API to serve it only when its recorded database digest matches the active legacy database.
- [ ] **Step 6: Run the focused test and verify it passes.** Run `rtk proxy .venv/Scripts/python.exe -m pytest backend/tests/test_graph_layout.py -q`. Expected: all graph map artifact tests pass.

## Task 2: Expose Release-Bound Map Data and Search

**Files:**
- Modify: `backend/app/api.py`
- Modify: `backend/tests/test_api.py`

**Interfaces:**
- `GET /api/v1/graph/map` streams the current release's validated `graph_map.json` as JSON and includes `X-Graph-Release` and `X-Graph-Snapshot` response headers. GZip middleware compresses the payload.
- `GET /api/v1/graph/search?q=<text>&community_id=<optional>&limit=<1..50>&release_id=<map-release>` returns `{release_id, results}` where each result has `id`, `label`, `community_id`, `community_label`, `url`, `anchor`, and a bounded text excerpt. A map release mismatch returns 409.
- `GET /api/v1/graph/node/{node_id}?release_id=<map-release>` returns full passage details and source provenance, and returns 409 when the map release has changed.
- Search input is bounded to 200 characters. Search uses the existing SQLite FTS5 index or safe parameterized matching, returns only graph member passages, and never invokes embeddings or generation.
- Graph map and search requests use the release selected by the existing `pin_release` middleware.

- [ ] **Step 1: Add API tests for a small test release.** Verify full map response counts and provenance, query results, optional community filtering, result limit, empty results, malformed bounds, missing graph artifact, and release change isolation.
- [ ] **Step 2: Run the focused API tests and confirm the new routes fail.** Run `rtk proxy .venv/Scripts/python.exe -m pytest backend/tests/test_api.py -q`. Expected: failures for the new route cases.
- [ ] **Step 3: Implement map loading from the release artifact.** Resolve the path through `current_release()`, reject absent or invalid artifacts with a typed 503 response, and return metadata with node and edge arrays.
- [ ] **Step 4: Implement bounded graph node search.** Validate `q`, `limit`, and community filter; safely query SQLite FTS5 joined to documents/passages; include community assignment from the matching graph map; return source and excerpt fields.
- [ ] **Step 5: Run the focused API tests and verify they pass.** Run `rtk proxy .venv/Scripts/python.exe -m pytest backend/tests/test_api.py -q`. Expected: all graph route cases pass.

## Task 3: Add the Sigma Renderer and Separate Graph Explorer

**Files:**
- Modify: `frontend/package.json`
- Create: `frontend/src/graphData.ts`
- Create: `frontend/src/CommunityGraph.tsx`
- Create: `frontend/src/GraphExplorer.tsx`
- Modify: `frontend/src/main.tsx`
- Modify: `frontend/src/style.css`

**Interfaces:**
- `GraphNode` has `id`, `label`, `node_type`, `community_id`, `community_label`, `x`, and `y`.
- `GraphEdge` has `source`, `target`, `type`, and optional `weight`.
- `CommunityGraph` accepts `{nodes: GraphNode[]; edges: GraphEdge[]; selectedId?: string; onSelect(id: string): void; visibleEdgeTypes: Set<string>}`.
- `GraphExplorer` owns loading/error state, map data, query, community selection, edge-type selection, and selected node details. It calls only `/api/v1/graph/map` and `/api/v1/graph/search`.

- [ ] **Step 1: Add the pinned rendering and layout dependencies.** Add the handoff's Sigma v4 packages and build-time `tsx`/`@types/node` to the frontend manifest.
- [ ] **Step 2: Define graph types and Graphology conversion.** Add validation for duplicate IDs and missing endpoints before conversion; color communities from a stable ordering and style semantic and structural edges separately.
- [ ] **Step 3: Build the Sigma map component with screen-sized nodes and community contours.** Keep Sigma options at module scope, use the v4 `pathCurved()` API, outline at most the 12 largest communities, and render saved node positions without browser layout computation.
- [ ] **Step 4: Build Graph explorer controls and detail navigation.** Add query results, community and edge-type filters, selected passage/document detail, source link, keyboard-operable results list, loading/empty/error states, and map selection synchronization.
- [ ] **Step 5: Add Search and Graph explorer navigation without moving or removing retrieval output.** Keep search as the initial section. The existing retrieval graph remains rendered with its search results while the new map is isolated in its own section/tab.
- [ ] **Step 6: Add responsive and light-theme styling.** Fit the wide map to the viewport, keep controls usable on narrow screens, and ensure contrast in the app’s existing light theme.
- [ ] **Step 7: Build the frontend.** Run `rtk npm.cmd run build` from `frontend`. Expected: TypeScript and Vite production build pass.

## Task 4: Port Retrieval Trace Interactions to Sigma

**Files:**
- Modify: `frontend/src/RetrievalGraph.tsx`
- Modify: `frontend/src/CommunityGraph.tsx`
- Modify: `frontend/src/graphData.ts`
- Modify: `frontend/src/style.css`
- Modify: `frontend/package.json`

**Interfaces:**
- Keep the existing `GraphData` shape and `RetrievalGraph({ graph, searchId, returned })` component contract so `main.tsx` search rendering remains unchanged.
- Retrieval-only state and trace roles remain in `RetrievalGraph`; shared renderer receives a normalized subset and selected ID.
- Retrieval neighbor expansion continues to call `/api/v1/graph/neighborhood?node_id=...&search_id=...` and preserves snapshot validation.

- [ ] **Step 1: Record parity cases for retrieval graph behavior.** Cover context-only, retrieval trace, community collapse, node hover preview, click selection, passage full text/source link, list browsing, zoom/fit, and neighbor expansion with loading/error states.
- [ ] **Step 2: Adapt retrieval graph and neighborhood records to shared graph types.** Map membership and context roles into explicit node attributes and map retrieval edge types without changing backend retrieval data.
- [ ] **Step 3: Port controls and interactions onto Sigma events.** Use node state/style changes for hover and selection; filter collapsed communities out of the retrieval subset; preserve all controls and explanatory legends.
- [ ] **Step 4: Remove Cytoscape only after no imports remain.** Remove `cytoscape` from `frontend/package.json` after checking imports across `frontend/src` and scripts.
- [ ] **Step 5: Build the frontend and verify parity manually or in existing browser coverage.** Run `rtk npm.cmd run build` from `frontend`; expected: a clean build. Inspect each parity case against the original behavior.

## Task 5: Verify Real-Release Performance and Document the Explorer

**Files:**
- Modify: `backend/tests/test_graph_layout.py`
- Modify: `backend/tests/test_api.py`
- Modify: `docs/WorkSafeBC_GraphRAG_Zero_Design.md`
- Modify: `README.md`

- [ ] **Step 1: Add release-scale acceptance checks.** Verify that map node and edge counts reconcile with source graph artifacts, all coordinates are finite, and repeated layout builds with the same release/config produce the same saved layout within the chosen numeric tolerance.
- [ ] **Step 2: Run focused and regression tests.** Run `rtk proxy .venv/Scripts/python.exe -m pytest backend/tests/test_graph_layout.py backend/tests/test_api.py -q`. Expected: all focused tests pass.
- [ ] **Step 3: Build the frontend and exercise the explorer on a real release.** Run `rtk npm.cmd run build` from `frontend`, start the existing local API/UI, and verify map counts, search-to-map selection, community/edge filters, source navigation, reload stability, and retrieval graph interactions on a typical laptop.
- [ ] **Step 4: Record measured artifact size and interaction performance.** Record graph-map bytes, initial load time, pan/zoom responsiveness, and any edge-layer defaults or contour-limit changes in the design doc; do not claim a target frame rate without measurement.
- [ ] **Step 5: Document build and use behavior.** Explain that the full Graph explorer is a corpus map, while the search-attached graph remains a query-specific retrieval trace; document release layout generation and data scope in README/design docs.

## Acceptance Criteria

- The separate Graph explorer displays every passage node in the active release, with node and edge counts matching source graph artifacts.
- Every graph node has saved finite x/y coordinates; the browser performs no force-layout work.
- Community separation is visible through stable colors/positions and outlines for up to 12 largest communities.
- Explorer search, community filter, edge-type filter, selected passage details, source links, map/list synchronization, and keyboard-accessible list navigation work.
- Search results and the existing retrieval graph remain available and retain their current retrieval-specific meaning and interactions.
- Release changes cannot serve a stale graph map or mix graph data from another snapshot.
- The frontend production build and focused backend tests pass; real-release performance observations are recorded.

## Reference

- `docs/Knowledge graph visualization implementation handoff.pdf` — Sigma v4 decisions, API pitfalls, synthetic 18,000-node example, and proposed community-aware layout.
- `backend/app/api.py` — current search graph trace and neighborhood API.
- `backend/app/graph.py`, `backend/app/structure.py`, `backend/app/pipeline.py` — graph build artifacts and versioned release construction.
- `frontend/src/RetrievalGraph.tsx`, `frontend/src/main.tsx` — current retrieval visualization interactions and placement.

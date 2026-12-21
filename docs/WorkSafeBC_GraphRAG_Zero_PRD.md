# WorkSafeBC GraphRAG Zero Search — Product Requirements Document (PRD)

**Version:** 1.2 · **Status:** POC requirements and verification baseline\
**Companion document:** `WorkSafeBC_GraphRAG_Zero_Design.md`\
**Audience:** AI coding agents, software engineers, product/research stakeholders

## 1. Executive summary

Build an independent, experimental AI-powered search service over an existing offline collection of WorkSafeBC HTML pages. Explore the GraphRAG Zero approach as deeply as practical: use embedding-derived graphs, hierarchical topic communities and representative, graph-guided retrieval to improve search and question answering without generative language-model extraction or summarization of the corpus.

The POC has two equally important outcomes: a usable search application and a reproducible environment for investigating how graph-guided retrieval changes evidence quality, cost and latency relative to conventional retrieval.

The high upfront cost of traditional LM-based knowledge extraction is the motivating problem. Do not implement other Microsoft GraphRAG generations or an LLM-extracted knowledge graph in this POC.

## 2. Product and research goals

| ID | Goal | Intended outcome |
|---|---|---|
| G1 | Minimize model-related indexing expense | No generative LLM calls during ingestion, indexing, graph construction, clustering or labeling. |
| G2 | Investigate GraphRAG Zero | Explore similarity graphs, topic hierarchies, topic vectors and relevant, representative evidence retrieval. |
| G3 | Exploit existing website structure | Test whether deterministic HTML links, headings, sections and breadcrumbs improve retrieval in conjunction with semantic graphs. |
| G4 | Offer a useful search experience | Support exact searches, natural-language searches, topic exploration, related content and optional source-grounded AI answers. |
| G5 | Measure improvements objectively | Compare controlled retrieval configurations using fixed questions and evidence budgets. |
| G6 | Maintain source fidelity | Trace every retrieved passage and generated claim to an included HTML source. |
| G7 | Make experimentation easy | Configurable algorithms, versioned artifacts, traceable experiments and repeatable evaluations. |

### Research question

> Can an embedding-derived topic graph, augmented with the existing structural relationships in WorkSafeBC HTML pages, retrieve more relevant and representative evidence than conventional hybrid search while avoiding generative LLM calls for indexing and retrieval?

### Hypotheses (to test, not assume)

- H1: Community-aware retrieval increases coverage of relevant themes and reduces redundant results on broad questions.
- H2: Explicit HTML links and section references improve linked/multi-source questions without materially harming direct lookup.
- H3: A combined relevance-and-diversity strategy preserves precision while providing broader evidence than pure nearest-neighbor retrieval.
- H4: Indexing and routine retrieval remain affordable because generative model usage is confined to optional answer generation.
- H5: Users benefit from discovering related documents and topics, even without requesting an AI answer.

## 3. Source corpus and scope

### In scope

- WorkSafeBC HTML content pages from the supplied snapshot or an explicitly requested bounded crawl of HTTPS URLs under `www.worksafebc.com/en/`. Crawling observes robots rules, is throttled, and outputs a versioned offline input directory.
- Original page URLs, document titles, cleaned body text, headings, subsections, lists, tables where parseable, anchors, breadcrumbs and retained metadata.
- Links between included pages and explicit cross-references that resolve unambiguously to included sections.
- Corpus-derived embeddings, semantic passage graphs, topic/community hierarchies, topic representative vectors and structural website graphs.
- Search UI, optional grounded AI answers, retrieval diagnostics, graph/topic exploration, incremental refresh of the offline corpus and benchmark tooling.

### Out of scope

- PDFs and ASP/ASPX (or other HTML) pages whose purpose is to wrap, embed, redirect to or display a PDF rather than supply substantive HTML content.
- Fetching or parsing PDF content, OCR, the separate legacy `/resources/` pass, crawling during indexing or retrieval, and indexing linked third-party content.
- Traditional LLM-based entity/relationship/claim extraction, LLM-generated community reports, proactive corpus summarization, and other Microsoft GraphRAG variants.
- Runtime LLM query planning, query expansion, relevance judging or reranking in the default retrieval path. Answer generation is a separate, explicitly requested operation.
- Full production compliance system, authoritative legal advice, definitive determination of obligations, or guarantee of complete WorkSafeBC coverage.
- User accounts, enterprise access controls, production deployment, personalization and fine-tuning custom models.

Treat the corpus as a versioned HTML snapshot. Preserve links to an excluded PDF or wrapper as non-indexed reference metadata if available; never ingest its content or cite it as retrieved evidence. A useful HTML content page may link to a PDF without becoming excluded. Classify by content and source manifest, not simply a file extension. Do not silently fetch anything missing.

**Supplied input.** The snapshot is defined by the 2,003 entries in `data/crawl_index.jsonl` and their corresponding files in `data/raw`. Future snapshots require verified URL-to-file mappings. The corpus HTML supplies the evidence. Prior exclusion records may inform the audit, and ontology-derived exports are outside scope.

A fresh workstation can acquire a corpus through the standalone crawler. It writes raw HTML, a URL-to-file manifest and local resume state. The crawl requires a contact email and an explicit page limit. The offline audit remains responsible for excluding wrappers and non-content pages.

## 4. Target users and scenarios

This is a research and demonstration POC; target personas help define representative tests, not production user commitments.

| Persona | Example need |
|---|---|
| Worker | Find relevant guidance using ordinary language. |
| Employer or supervisor | Locate related requirements and supporting resources across multiple pages. |
| Safety professional | Navigate between relevant sections, guidelines and supporting content. |
| Researcher/developer | Inspect why results were retrieved, compare configurations, measure quality and costs. |

Example searches (only answer from included content):

- Find a named regulation section or a specific HTML page.
- Find pages associated with preventing falls in a construction setting.
- Explore the major categories of resources relevant to workplace incident investigation.
- Compare the responsibilities discussed across multiple relevant pages.
- Find the text of a resource that exists only as an excluded PDF; indicate the coverage gap if no included evidence supports an answer.

## 5. Approach to explore

GraphRAG Zero is the research inspiration, not a requirement to duplicate undocumented Microsoft algorithms or use a particular Azure product. The POC implements a transparent, locally controllable approximation. Source: [Microsoft Research — The evolution of GraphRAG: Advancing systems and evaluation together](https://www.microsoft.com/en-us/research/story/the-evolution-of-graphrag-advancing-systems-and-evaluation-together/).

### Core retrieval layers

1. **Lexical baseline:** exact identifiers, titles and BM25-style full-text search.
2. **Semantic baseline:** embeddings of structurally coherent passages; vector similarity search.
3. **Semantic graph:** passage nodes connected by thresholded nearest-neighbor similarity.
4. **Topic hierarchy:** embedding-based graph communities, recursively organized where data supports meaningful subdivisions; compute centroid vectors and deterministic topic labels.
5. **Structural graph (POC extension):** page and section hierarchy, hyperlinks and resolved references, stored distinctly from inferred semantic associations.
6. **Graph-guided retrieval:** combine relevance scoring, topic discovery, topic-aware sampling, bounded structural/semantic expansion, deduplication and optional non-generative reranking.
7. **Answer generation:** optional model call supplied only with a bounded selection of original passages and citation metadata.

No inferred graph edge establishes legal meaning, applicability or a factual obligation by itself.

### Experiment configurations

| Mode | Enabled retrieval components |
|---|---|
| Lexical | Exact matches + lexical |
| Vector | Exact matches + vector |
| Hybrid (baseline) | Exact, lexical + vector |
| Zero-inspired | Hybrid + topic communities and representative sampling |
| Zero + structure | Zero-inspired + bounded explicit structural expansion |
| Optional ablation | Zero + semantic neighbor expansion, optional reranker, varying topic diversity |

Use the same corpus snapshot, embedding model, query set, output passage/token budget and (where applicable) answer model across comparisons. Modes are selectable in the developer UI and CLI. No mode may invoke a generative LLM for retrieval.

## 6. Functional requirements

Priority: **P0** required for working POC; **P1** required for expanded research/demo, after P0 works; **P2** optional if time permits.

| ID | Priority | Requirement |
|---|---|---|
| FR-01 | P0 | Offline ingestion via a manifest; classify eligible HTML, exclude PDF wrappers, clean content, deduplicate, log exclusion reasons, retain source provenance. |
| FR-02 | P0 | Structure-aware segmentation with stable IDs, section paths, anchors when available, source offsets and content hashes. |
| FR-03 | P0 | Build keyword/vector indexes from original passages with configurable embedding provider and batching/cache. |
| FR-04 | P0 | Build a sparse semantic similarity graph with explicit edge type, weight and build parameters. |
| FR-05 | P0 | Detect topic communities; store topic membership, centroids, deterministic labels and a hierarchy; expose topic statistics. |
| FR-06 | P0 | Build a distinct deterministic structural graph from retained HTML relationships; unresolved links remain metadata, not fabricated edges. |
| FR-07 | P0 | Implement all five main retrieval modes with bounded evidence budgets; exact lookups must not be displaced by diversity sampling. |
| FR-08 | P0 | Return ranked original passage evidence with URL, section, excerpt, document type, retrieval reasons and topic IDs. Group results by page for navigation while preserving distinct supporting passages. |
| FR-09 | P0 | Build search UI with search field, natural-language queries, results, snippets, source links, and dynamically derived topic/content-type filters. |
| FR-10 | P0 | Expose topic-based retrieval, representative sampling and linked evidence; show which topics and paths contributed to results. |
| FR-11 | P0 | Add opt-in AI answer generation with source IDs/citations, linked original page/anchor where available, insufficient-evidence behavior and scope warning. Search works without an LLM credential. |
| FR-12 | P0 | Build benchmark runner and export per-query and aggregate relevance, evidence coverage, diversity, latency and model usage. |
| FR-13 | P0 | Expose an index status/diagnostics view with corpus counts, exclusions, graph stats, active snapshot/config, and retrieval timing. |
| FR-14 | P1 | Topic explorer: hierarchy, label, representative passages, related communities and linked pages; selecting a topic filters or starts search. |
| FR-15 | P1 | Graph inspector: bounded local graph with typed edges, weights, provenance and accessible list/table alternative. No full-corpus hairball. |
| FR-16 | P1 | Compare modes side by side with shared query, budget, evidence IDs, scores, topics, paths and metrics. |
| FR-17 | P1 | Incremental ingestion via content hashes, reuse unchanged embeddings, invalidate affected artifacts, rebuild topic graph where needed, publish consistent versioned snapshot. |
| FR-18 | P2 | Optional relevance-diversity controls, non-generative cross-encoder reranking, alternative clustering algorithms and export of graph data. |

## 7. User experience

### Search

- Minimal independent search interface; clearly identify it as an experimental service using a limited offline HTML corpus, not an official WorkSafeBC product.
- Query input, ranked result cards, metadata filters, visible source anchors, related topics and passages.
- Ability to browse results without incurring generative model usage.
- Distinguish exact/source-linked evidence from semantic similarity and show retrieval explanations on demand.

### AI answer

- Explicit “Generate answer” action; bounded evidence set from the selected retrieval mode.
- Source citations beside claims, with references that open the original URL (or canonical page URL when anchors are unavailable).
- Where evidence is incomplete or conflicting, explain the uncertainty; do not fill gaps using model memory.
- State that excluded PDFs and PDF wrappers are not covered. Preserve important conditions, exceptions and dates. Never portray a similarity edge as a legal requirement.

### Research workspace

- Choose retrieval mode and key parameters.
- Explore topics and nearby documents.
- Inspect retrieved passages, community selection, expansion paths, timing and evidence/token limits.
- Compare result sets and export benchmark results for repeated experiments.

## 8. Quality and measurement

Establish a baseline before tuning the graph. Start with at least 60 manually reviewed queries (roughly 15 each: exact lookup, local semantic, linked/multi-document, broad thematic); add explicit out-of-scope/insufficient-evidence cases, and later expand per user feedback. Build question-specific gold source passages, relevant topic groups and supported assertions from the included HTML.

| Metric | What it measures |
|---|---|
| Exact lookup hit@1 / MRR | Ability to locate a named section or page. |
| Precision@k / nDCG@k / Recall@k | Relevance, ordering and breadth against reviewed passages. |
| Relevant-topic recall | Coverage of reviewer-identified relevant topic groups, not simply number of generated graph clusters. |
| Evidence assertion coverage | Fraction of gold assertions supported by at least one retrieved passage; review support independently of generated prose. |
| Redundancy | Fraction of near-duplicate or same-assertion results. |
| Citation validity / grounding | Resolvable source IDs and whether cited passages actually support claims. |
| Latency | Warm/cold query timings, retrieval separated from generation; p50/p95. |
| Cost/usage | Generative call count, embedding calls/tokens, computation, storage and estimated API cost (if paid providers used). |

Recommended benchmark workflow: hold corpus, test questions, embedding version and budgets fixed; compare modes; report metrics by question type and failure examples. Use a held-out set for final comparison. Manual validation is preferred; optional LLM judging is a separately enabled offline evaluation process and never part of live retrieval or indexing.

### Acceptance criteria / success gates

1. A clean checkout can index a small offline fixture corpus and serve the UI without an LLM key; the default local embedding model must be available or installed as a separate prerequisite.
2. Test fixtures prove PDF, PDF-wrapper and missing/unresolved material are excluded; all returned evidence is from included HTML.
3. Structural and semantic graph edges are distinguishable; every result and citation resolves to stored provenance.
4. Each required retrieval mode runs on the same snapshot; at least one broad query demonstrates broader relevant coverage through topic-aware sampling than hybrid baseline, or the limitation is explicitly recorded with benchmark results.
5. Generative model call count is exactly zero for index build and search/topic exploration. With a configured provider, a normal optional answer uses at most one generation request (no hidden retries/repair calls).
6. Benchmark produces reproducible comparison reports and shows whether exact lookup precision is preserved and broad evidence coverage improves. Improvement is a hypothesis, not a promised result.
7. Search operates within configurable candidate, traversal and final context limits. Suggested initial warm retrieval target: p95 under 2 seconds on a declared reference corpus/hardware; report actual performance rather than claim production SLA.
8. The application abstains or identifies missing evidence on unsupported questions; invalid citation IDs never display as verified sources.
9. A scope notice identifies the corpus as HTML-only and independent. The acquisition command skips PDF targets, never submits PDF download forms, and performs no OCR. All indexing and retrieval operate on local HTML snapshots.

## 9. Delivery milestones

1. **Foundation:** input audit/fixtures, parser, passage store, exact/lexical/vector retrieval.
2. **GraphRAG Zero core:** semantic graph, topic hierarchy, centroids, topic sampling and ablation modes.
3. **Structural augmentation:** explicit reference graph and bounded traversal with traces.
4. **Search service:** UI, filters, provenance, optional cited answers and diagnostics.
5. **Evaluation:** benchmark runner, reviewed test set, comparison report and documented limits.
6. **Exploration and iteration:** topic/graph explorer, side-by-side comparison, incremental refresh and tunable parameters.

Implement functional vertical slices with tests. Do not substitute mocked search results for the real retrieval pipeline.

## 10. Constraints and open decisions

- The initial corpus and URL mapping have been audited. Possible PDF wrappers held for review and extraction accuracy across templates remain open quality checks.
- The reference POC runs locally on Windows with CPU embeddings. The optional answer model is configured separately. Production deployment remains outside scope.
- GraphRAG Zero's exact proprietary implementation is not specified by the research article. The algorithms in the companion design are proposed POC equivalents, with experiments to validate them.
- Numerical performance budgets and sample sizes are initial design targets, subject to actual measurements.
- Do not expand source scope or add extractive generative agents without explicit approval.

## 11. Current POC results and remaining acceptance work

The full offline snapshot is published and all five required modes are available in the search interface. The corpus audit classified 1,841 inputs as eligible before content deduplication, producing 1,736 canonical HTML pages, 105 aliases and 17,685 passages. The other 162 inputs comprised 39 clear PDF wrappers, 41 possible wrappers held for review, 76 utility pages and six pages without extractable main text. See the [Technical Design Document](WorkSafeBC_GraphRAG_Zero_Design.md#16-current-implementation-and-verification) for implementation details.

The first full-corpus comparison covers 60 in-scope questions and three out-of-scope questions. It ran all five required modes plus the semantic-neighbor ablation with a common 12-passage limit and recorded zero generative calls. These are provisional judgments against selected passages. The holdout has five questions per in-scope class. Domain review and further evidence annotation are still required. [Full comparison report](../data/eval/full-comparison/report.md)

| Holdout measure | Hybrid | Zero-inspired | Zero + structure |
|---|---:|---:|---:|
| Exact hit@1 | 100% | 100% | 100% |
| Broad relevant-topic recall | 20.0% | 13.3% | 26.7% |
| Linked relevant-topic recall | 30.0% | 40.0% | 70.0% |
| Broad query p95 | 232 ms | 354 ms | 2,648 ms |
| Linked query p95 | 259 ms | 414 ms | 2,890 ms |

Structural expansion improved linked topic coverage in this comparison while exceeding the suggested two-second warm retrieval target on several holdout classes. Topic-guided retrieval alone had lower broad topic recall than hybrid. All modes returned passages for the three out-of-scope questions in the offline runner, which exercises the retrieval engine directly. The live search API separately warns and returns empty evidence for explicit requests for full PDF text. General unsupported-query detection remains open.

The automated suite, real-model fixture comparison, and staged refresh and rollback were verified. The optional answer path was tested with a simulated provider. A live provider run and claim-level grounding review remain open. The acceptance criteria in §8 remain in force.

## References

- Microsoft Research, [The evolution of GraphRAG: Advancing systems and evaluation together](https://www.microsoft.com/en-us/research/story/the-evolution-of-graphrag-advancing-systems-and-evaluation-together/).
- Microsoft Learn, [Knowledge graph features overview](https://learn.microsoft.com/en-us/azure/search/knowledge-graph-features-overview) (topic versus entity graph distinction).
- Microsoft, [BenchmarkQED](https://microsoft.github.io/benchmark-qed/) (optional evaluation inspiration/tooling).
- WorkSafeBC, [Searchable OHS Regulation and related materials](https://www.worksafebc.com/en/law-policy/occupational-health-safety/searchable-ohs-regulation) (context for structural source relationships; not a request to scrape additional pages).

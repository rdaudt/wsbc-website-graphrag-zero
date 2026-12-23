import type { GraphData } from './RetrievalGraph';
import { ErrorBoundary } from './ErrorBoundary';
import { lazy, Suspense, useEffect, useState, type FormEvent } from 'react';
import { createRoot } from 'react-dom/client';
import './style.css';

const GraphExplorer = lazy(() => import('./GraphExplorer').then(module => ({ default: module.GraphExplorer })));
const RetrievalGraph = lazy(() => import('./RetrievalGraph').then(module => ({ default: module.RetrievalGraph })));

type Evidence = { id:string; document_id:string; title:string; url:string; anchor:string|null; section:string[]; text:string; kind:string; retrieval_reasons:string[]; topic_ids?:string[] };
type Results = { graph?:GraphData; warnings?:string[]; mode:string; search_id:string; results:Evidence[]; trace:{ retrieval_ms:number } };
type Topic = {id:string;label:string;size:number};
type Answer = { answer?:string; status_message?:string; coverage_status:string; citations:{handle:string;url:string;anchor:string|null;title?:string|null}[] };
type PublicAnswer = {question:string; answer:string; sources:{title:string; url:string}[]};
const modes = [['lexical','Keyword'],['vector','Semantic'],['hybrid','Hybrid'],['zero','Topic-guided'],['zero_structure','Topic and link-guided']];

function source(url:string, anchor:string|null) {
  return anchor ? url + '#' + encodeURIComponent(anchor) : url;
}

function AnswerSources({citations}:{citations:Answer['citations']}) {
  if (!citations.length) return null;
  return <ul>{citations.map(item=><li key={item.handle}>
    <a target="_blank" rel="noopener noreferrer" href={source(item.url,item.anchor)}>
      [{item.handle}] {item.title?.trim() || item.url}
    </a>
  </li>)}</ul>;
}

async function post<T>(route:string,body:object):Promise<T> {
  const response = await fetch('/api/v1/' + route,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const payload = await response.json();
  if (!response.ok) throw new Error(typeof payload.detail === 'string' ? payload.detail : 'Check the search input.');
  return payload;
}

function readPublicAnswer(raw:string):PublicAnswer {
  const value = JSON.parse(raw);
  if (typeof value?.question !== 'string' || !value.question.trim() || value.question.length > 500 ||
      typeof value.answer !== 'string' || !value.answer.trim() || !Array.isArray(value.sources)) {
    throw new Error('Invalid capture.');
  }
  const sources = value.sources.filter((item:unknown) => {
    if (typeof item !== 'object' || item === null || !('url' in item) || !('title' in item) ||
        typeof item.url !== 'string' || typeof item.title !== 'string') return false;
    try {
      return ['http:', 'https:'].includes(new URL(item.url).protocol);
    } catch {
      return false;
    }
  });
  return {question:value.question, answer:value.answer, sources};
}

function AnswerComparison({publicAnswer}:{publicAnswer:PublicAnswer}) {
  const [mode,setMode] = useState('zero_structure');
  const [answer,setAnswer] = useState<Answer|null>(null);
  const [status,setStatus] = useState('');
  const [busy,setBusy] = useState(false);
  const [rating,setRating] = useState('');
  const [note,setNote] = useState('');

  async function compare(event:FormEvent) {
    event.preventDefault();
    setBusy(true); setStatus('Searching…'); setAnswer(null); setRating(''); setNote('');
    try {
      const found = await post<Results>('search',{query:publicAnswer.question,mode});
      setStatus('Generating answer…');
      const generated = await post<Answer>('answers',{search_id:found.search_id});
      setAnswer(generated);
      setStatus('');
    } catch(error) { setStatus(String(error)); }
    finally { setBusy(false); }
  }

  return <main className="answer-review">
    <header><h1>Compare answers</h1><p>{publicAnswer.question}</p></header>
    <form onSubmit={compare}>
      <label htmlFor="review-mode">Retrieval mode</label>
      <select id="review-mode" value={mode} disabled={busy} onChange={event=>setMode(event.target.value)}>
        {modes.map(([value,label])=><option key={value} value={value}>{label}</option>)}
      </select>
      <button disabled={busy}>Generate GraphRAG Zero answer</button>
    </form>
    <p role="status">{status}</p>
    <div className="answer-comparison">
      <section>
        <h2>GraphRAG Zero</h2>
        {answer && <>
          <p>{answer.answer ?? answer.status_message ?? ('Coverage status — ' + answer.coverage_status)}</p>
          <AnswerSources citations={answer.citations}/>
        </>}
      </section>
      <section>
        <h2>WorkSafeBC public search</h2>
        <p>{publicAnswer.answer}</p>
        {!!publicAnswer.sources.length && <ul>{publicAnswer.sources.map(item=><li key={item.url}>
          <a target="_blank" rel="noopener noreferrer" href={item.url}>{item.title}</a>
        </li>)}</ul>}
      </section>
    </div>
    {answer && ['sufficient','partial','insufficient'].includes(answer.coverage_status) && <section>
      <label htmlFor="review-rating">How close are the answers?</label>
      <select id="review-rating" value={rating} onChange={event=>setRating(event.target.value)}>
        <option value="">Choose a rating</option>
        {['Close','Mostly close','Materially different'].map(label=><option key={label}>{label}</option>)}
      </select>
      <label htmlFor="review-note">Reviewer note (optional)</label>
      <textarea id="review-note" value={note} onChange={event=>setNote(event.target.value)} />
    </section>}
  </main>;
}

function App() {
  const [query,setQuery] = useState('');
  const [mode,setMode] = useState('zero_structure');
  const [results,setResults] = useState<Results|null>(null);
  const [status,setStatus] = useState('');
  const [busy,setBusy] = useState(false);
  const [answer,setAnswer] = useState<Answer|null>(null);
  const [kind,setKind] = useState('');
  const [topicFilter,setTopicFilter] = useState<Topic|null>(null);
  const [comparison,setComparison] = useState<Results[]>([]);
  const [topics,setTopics] = useState<Topic[]|null>(null);
  const [topicName,setTopicName] = useState('');
  const [related,setRelated] = useState<Topic[]>([]);
  const [representatives,setRepresentatives] = useState<Pick<Evidence,'id'|'title'|'url'|'anchor'|'text'>[]>([]);
  const [edges,setEdges] = useState<Record<string,unknown>[]|null>(null);
  const [activeTab,setActiveTab] = useState<'search'|'graph'>('search');
  const [diagnostics,setDiagnostics] = useState<{document_types?:Record<string,number>}|null>(null);
  useEffect(()=>{
    fetch('/api/v1/index/status').then(response=>response.json()).then(data=>{
      setDiagnostics(data);
      if(!data.semantic) setMode('lexical');
    }).catch(()=>{});
  },[]);
  const types = Object.keys(diagnostics?.document_types ?? {});
  const pages = new Map<string,Evidence[]>();
  for (const row of results?.results ?? []) {
    pages.set(row.document_id,[...(pages.get(row.document_id) ?? []),row]);
  }

  async function run(event:FormEvent) {
    event.preventDefault();
    setBusy(true); setStatus('Searching…'); setAnswer(null); setKind(''); setResults(null);
    try {
      const found = await post<Results>('search',{query,mode,include_graph:true,document_type:kind||null,topic_id:topicFilter?.id??null});
      setResults(found);
      setStatus(found.results.length ? found.results.length + ' passages · ' + Math.round(found.trace.retrieval_ms) + ' ms' : found.warnings?.[0] ?? 'No matching HTML passages.');
    } catch(error) { setStatus(String(error)); }
    finally { setBusy(false); }
  }

  async function generate() {
    if (!results) return;
    setBusy(true); setStatus('Generating answer…');
    try {
      const response = await post<Answer>('answers',{search_id:results.search_id});
      setAnswer(response);
      setStatus(response.coverage_status === 'unverified' ? 'Answer unavailable.' : 'Answer request complete.');
    } catch(error) { setStatus(String(error)); }
    finally { setBusy(false); }
  }

  async function explore(topic?:Topic) {
    try {
      const response = await fetch('/api/v1/topics' + (topic ? '?parent_id=' + topic.id : ''));
      if (!response.ok) throw new Error('Topic graph unavailable.');
      setTopics((await response.json()).topics);
      setTopicName(topic?.label ?? '');
      const records = topic ? await fetch('/api/v1/topics/' + topic.id + '/passages') : null;
      const detail = records?.ok ? await records.json() : null;
      setRepresentatives(detail?.results ?? []);
      setRelated(detail?.related ?? []);
    } catch(error) { setStatus(String(error)); }
  }

  async function inspect(id:string) {
    try {
      const response = await fetch('/api/v1/graph/neighborhood?node_id=' + id);
      if (!response.ok) throw new Error('Graph neighborhood unavailable.');
      setEdges((await response.json()).edges);
    } catch(error) { setStatus(String(error)); }
  }

  return <main>
    <header><h1>WorksafeBC GraphRag Zero Search</h1><p>Experimental search over an offline collection of WorkSafeBC HTML pages. PDFs and wrappers are excluded. This is an independent service.</p></header>
    <nav className="app-tabs" role="tablist" aria-label="Application sections">
      <button type="button" role="tab" id="search-tab" aria-selected={activeTab==='search'}
        aria-controls="search-panel" onClick={()=>setActiveTab('search')}>Search</button>
      <button type="button" role="tab" id="graph-tab" aria-selected={activeTab==='graph'}
        aria-controls="graph-panel" onClick={()=>setActiveTab('graph')}>Graph explorer</button>
    </nav>
    <div role="tabpanel" id="search-panel" aria-labelledby="search-tab" hidden={activeTab!=='search'}>
    <form onSubmit={run}>
      <label htmlFor="query">Search the collection</label>
      <div className="search"><input id="query" value={query} onChange={event=>setQuery(event.target.value)} maxLength={500} required/><button disabled={busy}>Search</button></div>
      <label htmlFor="mode">Retrieval mode</label>
      <select id="mode" value={mode} onChange={event=>setMode(event.target.value)}>{modes.map(([value,label])=><option key={value} value={value}>{label}</option>)}</select>
      <label>Content type <select value={kind} onChange={event=>setKind(event.target.value)}><option value="">All</option>{types.map(type=><option key={type}>{type}</option>)}</select></label>
      {topicFilter && <button type="button" onClick={()=>setTopicFilter(null)}>Clear topic: {topicFilter.label}</button>}
    </form>
    <div className="actions">
      <button type="button" disabled={!query.trim() || busy} onClick={async()=>{
        setBusy(true); setStatus('Comparing modes...');
        try {setComparison((await post<{results:Results[]}>('experiments/compare',{query,mode,limit:5,document_type:kind||null,topic_id:topicFilter?.id??null})).results);setStatus('Comparison complete.');}
        catch(error){setStatus(String(error));} finally{setBusy(false);}
      }}>Compare modes</button>
      <button type="button" onClick={()=>explore()}>Explore topics</button>
    </div>
    <p role="status">{status}</p>
    {results?.graph && <Suspense fallback={<p role="status">Loading retrieval graph…</p>}>
      <ErrorBoundary key={results.search_id} label="Retrieval graph"><RetrievalGraph graph={results.graph}
        searchId={results.search_id} returned={results.results.map(row=>row.id)} /></ErrorBoundary>
    </Suspense>}
    {!!comparison.length && <section><h2>Mode comparison</h2><div className="comparison">{comparison.map(run=><div key={run.mode}>
      <h3>{modes.find(([key])=>key===run.mode)?.[1]}</h3><p>{Math.round(run.trace.retrieval_ms)} ms</p>
      <ol>{run.results.map(row=><li key={row.id}><a target="_blank" rel="noopener noreferrer" href={source(row.url,row.anchor)}>{row.title}</a></li>)}</ol>
    </div>)}</div></section>}
    {topics && <section><h2>{topicName || 'Topics'}</h2>
      {topicName && <button type="button" onClick={()=>explore()}>Root topics</button>}
      <ul>{topics.map(topic=><li key={topic.id}><button type="button" onClick={()=>explore(topic)}>{topic.label} ({topic.size})</button> <button type="button" onClick={()=>setTopicFilter(topic)}>Filter search</button></li>)}</ul>
      {!!related.length && <ul aria-label="Related topics">{related.map(topic=><li key={topic.id}>
        <button type="button" onClick={()=>explore(topic)}>{topic.label}</button>
      </li>)}</ul>}
      {representatives.map(row=><details key={row.id}><summary>{row.title}</summary><p>{row.text}</p><a target="_blank" rel="noopener noreferrer" href={source(row.url,row.anchor)}>Open source</a></details>)}
    </section>}
    {edges && <section><h2>Passage neighborhood</h2><table><thead><tr><th>Type</th><th>Target</th><th>Link or weight</th></tr></thead>
      <tbody>{edges.map((edge,i)=><tr key={i}><td>{String(edge.type)}</td><td>{String(edge.target_url ?? edge.target ?? '')}</td>
      <td>{String(edge.href ?? edge.weight ?? '')}</td></tr>)}</tbody></table>{!edges.length&&<p>No nearby edges.</p>}
      <button type="button" onClick={()=>setEdges(null)}>Close</button></section>}
    {!!results?.results.length && <div className="actions">
      <button type="button" onClick={generate} disabled={busy}>Generate answer</button>
    </div>}
    {answer && <section aria-label="AI answer"><h2>AI answer</h2><p>{answer.answer ?? answer.status_message ?? ('Coverage status — ' + answer.coverage_status)}</p>
      <AnswerSources citations={answer.citations}/>
    </section>}
    {[...pages.values()].map(rows=><article key={rows[0].document_id}>
      <h2><a target="_blank" rel="noopener noreferrer" href={rows[0].url}>{rows[0].title || rows[0].url}</a></h2>
      {rows.map(row=><details key={row.id} open={row===rows[0]}>
        <summary>{row.section.join(' › ') || 'Source excerpt'}</summary>
        <p className="excerpt">{row.text}</p>
        <p><a target="_blank" rel="noopener noreferrer" href={source(row.url,row.anchor)}>Open source</a> · {row.retrieval_reasons.join(', ')}</p><button type="button" onClick={()=>inspect(row.id)}>Inspect links</button>
      </details>)}
    </article>)}
    <details onToggle={event=>{if(event.currentTarget.open && !diagnostics) fetch('/api/v1/index/status').then(response=>response.json()).then(setDiagnostics).catch(()=>setStatus('Diagnostics unavailable.'));}}>
      <summary>Index diagnostics</summary>{diagnostics && <pre>{JSON.stringify(diagnostics,null,2)}</pre>}
    </details>
    </div>
    <div role="tabpanel" id="graph-panel" aria-labelledby="graph-tab" hidden={activeTab!=='graph'}>
      {activeTab==='graph' && <Suspense fallback={<p role="status">Loading graph explorer…</p>}><ErrorBoundary label="Graph explorer"><GraphExplorer/></ErrorBoundary></Suspense>}
    </div>
  </main>;
}

const root = createRoot(document.getElementById('root')!);
const captured = new URLSearchParams(window.location.hash.slice(1)).get('publicAnswer');
if (captured === null) {
  root.render(<App/>);
} else {
  window.history.replaceState(null, '', window.location.pathname + window.location.search);
  try {
    root.render(<AnswerComparison publicAnswer={readPublicAnswer(captured)}/>);
  } catch {
    root.render(<main><p>The captured answer could not be read. Try capturing it again in Chrome.</p></main>);
  }
}

import { useEffect, useState, type FormEvent } from 'react';
import { createRoot } from 'react-dom/client';
import './style.css';

type Evidence = { id:string; document_id:string; title:string; url:string; anchor:string|null; section:string[]; text:string; kind:string; retrieval_reasons:string[]; topic_ids?:string[] };
type Results = { warnings?:string[]; mode:string; search_id:string; results:Evidence[]; trace:{ retrieval_ms:number } };
type Topic = {id:string;label:string;size:number};
type Answer = { answer?:string; status_message?:string; coverage_status:string; citations:{handle:string;url:string;anchor:string|null}[] };
const modes = [['lexical','Keyword'],['vector','Semantic'],['hybrid','Hybrid'],['zero','Topic-guided'],['zero_structure','Topic and link-guided']];

function source(url:string, anchor:string|null) {
  return anchor ? url + '#' + encodeURIComponent(anchor) : url;
}

async function post<T>(route:string,body:object):Promise<T> {
  const response = await fetch('/api/v1/' + route,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const payload = await response.json();
  if (!response.ok) throw new Error(typeof payload.detail === 'string' ? payload.detail : 'Check the search input.');
  return payload;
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
      const found = await post<Results>('search',{query,mode,document_type:kind||null,topic_id:topicFilter?.id??null});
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
    <header><h1>WorkSafeBC HTML Search</h1><p>Experimental search over an offline collection of WorkSafeBC HTML pages. PDFs and wrappers are excluded. This is an independent service.</p></header>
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
      <ul>{answer.citations.map(item=><li key={item.handle}><a target="_blank" rel="noopener noreferrer" href={source(item.url,item.anchor)}>{item.handle} source</a></li>)}</ul>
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
  </main>;
}

createRoot(document.getElementById('root')!).render(<App/>);

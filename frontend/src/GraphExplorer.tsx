import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { CommunityGraph } from './CommunityGraph';
import type { GraphMap } from './graphData';

type SearchResult = {
  id: string; label: string; community_id: string; community_label: string;
  title: string; url: string; anchor: string | null; text: string;
};
type NodeDetail = SearchResult & { section: string[] };
type MapPayload = GraphMap & { release_id: string; snapshot_id: string; node_count: number; edge_count: number };
const source = (url: string, anchor: string | null) => anchor ? `${url}#${encodeURIComponent(anchor)}` : url;

export function GraphExplorer() {
  const [map, setMap] = useState<MapPayload | null>(null);
  const [status, setStatus] = useState('Loading the active graph map…');
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<SearchResult[]>([]);
  const [selected, setSelected] = useState<string>();
  const [detail, setDetail] = useState<NodeDetail | null>(null);
  const [community, setCommunity] = useState('');
  const [edgeTypes, setEdgeTypes] = useState<Set<string>>(new Set(['semantic_similarity']));
  const [hovered, setHovered] = useState<string>();
  const inspectToken = useRef(0);

  useEffect(() => {
    let cancelled = false;
    fetch('/api/v1/graph/map').then(async response => {
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || 'Graph map unavailable.');
      if (!cancelled) {
        setMap({ ...payload, release_id: response.headers.get('X-Graph-Release') || 'legacy',
          snapshot_id: response.headers.get('X-Graph-Snapshot') || '',
          node_count: payload.nodes.length, edge_count: payload.edges.length });
        setStatus('');
      }
    }).catch(error => { if (!cancelled) setStatus(String(error)); });
    return () => { cancelled = true; };
  }, []);

  const leaves = useMemo(() => map?.communities.filter(item =>
    !map.communities.some(child => child.parent_id === item.id)) ?? [], [map]);
  const visibleNodes = useMemo(() => {
    if (!map) return [];
    return community ? map.nodes.filter(node => node.community_id === community) : map.nodes;
  }, [map, community]);
  const visibleIds = useMemo(() => new Set(visibleNodes.map(node => node.id)), [visibleNodes]);
  const visibleEdges = useMemo(() => map?.edges.filter(edge => visibleIds.has(edge.source) && visibleIds.has(edge.target)) ?? [], [map, visibleIds]);
  const hoveredNode = map?.nodes.find(node => node.id === hovered);

  function scope(params: URLSearchParams) {
    params.set('release_id', map?.release_id ?? 'legacy');
    if (map?.snapshot_id) params.set('snapshot_id', map.snapshot_id);
    return params;
  }

  async function inspect(id: string) {
    const token = ++inspectToken.current;
    setSelected(id);
    try {
      const params = scope(new URLSearchParams());
      const response = await fetch('/api/v1/graph/node/' + encodeURIComponent(id) + '?' + params);
      const payload = await response.json();
      if (token !== inspectToken.current) return;
      if (!response.ok) throw new Error(payload.detail || 'Passage details unavailable.');
      setDetail(payload);
    } catch (error) { if (token === inspectToken.current) setStatus(String(error)); }
  }

  async function search(event: FormEvent) {
    event.preventDefault();
    setStatus('Searching graph nodes…');
    try {
      const params = scope(new URLSearchParams({ q: query, limit: '30' }));
      if (community) params.set('community_id', community);
      const response = await fetch('/api/v1/graph/search?' + params);
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || 'Graph search unavailable.');
      setResults(payload.results);
      setStatus(payload.results.length ? `${payload.results.length} matching passages` : 'No matching passages.');
      if (payload.results[0]) await inspect(payload.results[0].id);
    } catch (error) { setStatus(String(error)); }
  }

  function toggleEdge(type: string) {
    setEdgeTypes(current => {
      const updated = new Set(current);
      if (updated.has(type)) updated.delete(type); else updated.add(type);
      return updated;
    });
  }

  if (!map) return <section aria-label="Graph explorer"><h2>Graph explorer</h2><p role="status">{status}</p></section>;
  return <section className="graph-explorer" aria-label="Full graph explorer">
    <header className="explorer-heading">
      <h2>Graph explorer</h2>
      <p>Browse {map.node_count.toLocaleString()} passages and {map.edge_count.toLocaleString()} relationships from release {map.release_id.slice(0, 12)}.</p>
      <p>Node color and position show topic communities. Outlines mark the 12 largest communities. Select a passage to center the map and inspect its source.</p>
    </header>
    <div className="explorer-controls">
      <form onSubmit={search}>
        <label htmlFor="graph-search">Search passage text and headings</label>
        <div className="search"><input id="graph-search" value={query} maxLength={200} required
          onChange={event => setQuery(event.target.value)} /><button>Search graph</button></div>
      </form>
      <div className="community-field">
        <label htmlFor="graph-community">Community</label>
        <select id="graph-community" value={community} onChange={event => { inspectToken.current++; setCommunity(event.target.value); setResults([]); setDetail(null); }}>
          <option value="">All communities</option>
          {leaves.map(item => <option key={item.id} value={item.id}>{item.label} ({item.size})</option>)}
        </select>
      </div>
      <fieldset className="edge-filters"><legend>Relationship layers</legend>
        {[...new Set(map.edges.map(edge => edge.type))].map(type => <label key={type}>
          <input type="checkbox" checked={edgeTypes.has(type)} onChange={() => toggleEdge(type)} /> {type.replaceAll('_', ' ')}
        </label>)}
      </fieldset>
    </div>
    <p className="explorer-status" role="status">{status}</p>
    <div className="explorer-layout">
      <div className="explorer-map-wrap">
        <CommunityGraph nodes={visibleNodes} edges={visibleEdges} selectedId={selected}
          onSelect={id => void inspect(id)} onHover={setHovered} visibleEdgeTypes={edgeTypes} showCameraControls />
        <p className="map-hover">{hoveredNode && <><strong>{hoveredNode.label}</strong> · {hoveredNode.community_label}</>}</p>
      </div>
      <aside className="explorer-details" aria-label="Graph node details">
        {!!results.length && <section><h3>Search results</h3><ol>
          {results.map(row => <li key={row.id}><button type="button" onClick={() => void inspect(row.id)}
            aria-current={selected === row.id ? 'true' : undefined}>{row.label} · {row.community_label}</button></li>)}
        </ol></section>}
        {detail ? <article>
          <p className="community-badge">{detail.community_label}</p>
          <h3>{detail.title}</h3>
          <p>{detail.section.join(' › ')}</p>
          <p className="node-text">{detail.text}</p>
          <a target="_blank" rel="noopener noreferrer" href={source(detail.url, detail.anchor)}>Open source</a>
        </article> : <p>Select a node on the map or search the graph to inspect a passage.</p>}
      </aside>
    </div>
  </section>;
}

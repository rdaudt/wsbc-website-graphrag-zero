import { useMemo, useState } from 'react';
import { CommunityGraph } from './CommunityGraph';
import type { GraphEdge, GraphNode } from './graphData';

type Passage = { id: string; title: string; text: string; url: string; anchor: string | null };
type Edge = { source: string; target: string; type: string };
type Neighborhood = { nodes: Passage[]; edges: Edge[] };
export type GraphData = Neighborhood & {
  seeds: string[];
  communities: { id: string; label: string }[];
  memberships: Record<string, string>;
  context: { id: string; handle: string }[];
};

export function RetrievalGraph({ graph, searchId, returned }: {
  graph: GraphData; searchId: string; returned: string[];
}) {
  const [preview, setPreview] = useState<string>();
  const [selected, setSelected] = useState<string>();
  const [contextOnly, setContextOnly] = useState(false);
  const [showTrace, setShowTrace] = useState(false);
  const [collapsed, setCollapsed] = useState<string[]>([]);
  const [extra, setExtra] = useState<Neighborhood>({ nodes: [], edges: [] });
  const [expanded, setExpanded] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const handles = useMemo(() => new Map(graph.context.map(({ id, handle }) => [id, handle])), [graph.context]);
  const nodes = useMemo(() => [...new Map([...graph.nodes, ...extra.nodes].map(node => [node.id, node])).values()],
    [graph.nodes, extra.nodes]);
  const visible = contextOnly
    ? graph.context.flatMap(({ id }) => nodes.filter(node => node.id === id))
    : nodes.filter(node => (showTrace || returned.includes(node.id) || extra.nodes.some(item => item.id === node.id))
      && (!showTrace || !collapsed.includes(graph.memberships[node.id])));
  const candidates = graph.nodes.filter(node => !returned.includes(node.id));
  const roles = (id: string) => [
    handles.has(id) && 'Prepared for the model',
    graph.seeds.includes(id) && 'Retrieval seed',
    graph.memberships[id] && 'Sampled from a community',
    graph.edges.some(edge => edge.target === id) && 'Reached through a link',
    returned.includes(id) && 'Returned in search',
    candidates.some(node => node.id === id) && 'Outside the prepared context',
    !graph.nodes.some(node => node.id === id) && 'Added by exploring neighbors',
  ].filter(Boolean).join(' · ');
  const passage = visible.find(node => node.id === selected);
  const hovered = visible.find(node => node.id === preview);

  const mapNodes = useMemo(() => {
    const groups = new Map<string, Passage[]>();
    visible.forEach(node => {
      const community = graph.memberships[node.id] ?? 'retrieval-context';
      if (!groups.has(community)) groups.set(community, []);
      groups.get(community)!.push(node);
    });
    const labels = new Map(graph.communities.map(item => [item.id, item.label]));
    const ordered = [...groups].sort((a, b) => a[0].localeCompare(b[0]));
    const output: GraphNode[] = [];
    ordered.forEach(([community, members], groupIndex) => {
      const centerAngle = groupIndex * 2.39996;
      const centerRadius = ordered.length < 2 ? 0 : 100 * Math.sqrt(groupIndex + 1);
      members.sort((a, b) => a.id.localeCompare(b.id)).forEach((node, index) => {
        const angle = index * 2.39996;
        const radius = 24 * Math.sqrt(index);
        output.push({ id: node.id, label: handles.get(node.id) ?? node.title.slice(0, 32),
          node_type: 'passage', community_id: community,
          community_label: labels.get(community) ?? 'Retrieval context',
          x: centerRadius * Math.cos(centerAngle) + radius * Math.cos(angle),
          y: centerRadius * Math.sin(centerAngle) + radius * Math.sin(angle),
          color: handles.has(node.id) ? '#047857' : returned.includes(node.id) ? '#2563eb' : '#7b8794',
          size: handles.has(node.id) ? 8 : returned.includes(node.id) ? 6 : 4,
        });
      });
    });
    return output;
  }, [visible, graph.communities, graph.memberships, handles, returned]);
  const mapEdges = useMemo(() => {
    const included = new Set(visible.map(node => node.id));
    const byKey = new Map<string, GraphEdge>();
    [...graph.edges, ...extra.edges].forEach(edge => {
      if (!included.has(edge.source) || !included.has(edge.target)) return;
      const key = JSON.stringify([edge.source, edge.target, edge.type]);
      const explored = extra.edges.includes(edge);
      byKey.set(key, { source: edge.source, target: edge.target, type: edge.type,
        color: explored ? '#596a7a55' : edge.type === 'semantic_similarity' ? '#64748b99' : '#226650bb',
        size: explored ? 1 : edge.type === 'semantic_similarity' ? 0.7 : 1.3 });
    });
    return [...byKey.values()];
  }, [graph.edges, extra.edges, visible]);
  const edgeTypes = useMemo(() => new Set(mapEdges.map(edge => edge.type)), [mapEdges]);

  async function expand(id: string) {
    setLoading(true);
    setError('');
    try {
      const params = new URLSearchParams({ node_id: id, search_id: searchId });
      const response = await fetch('/api/v1/graph/neighborhood?' + params);
      if (!response.ok) throw new Error((await response.json()).detail || 'Neighborhood unavailable.');
      const neighbors: Neighborhood = await response.json();
      setExtra(current => ({ nodes: [...current.nodes, ...neighbors.nodes], edges: [...current.edges, ...neighbors.edges] }));
      setExpanded(current => [...current, id]);
    } catch (failure) { setError(String(failure)); }
    finally { setLoading(false); }
  }

  if (!graph.nodes.length && !graph.communities.length) return null;
  return <section className="retrieval-graph" aria-label="Retrieval graph">
    <h2>Retrieval graph</h2>
    <p>This graph shows how the search prepared context for your question. Hover over a passage for a preview,
      select it to pin the full text, or turn on the retrieval trace to see how search explored passages and communities.</p>
    <ul className="graph-legend">
      <li><span className="graph-key context-key" /> <strong>{graph.context.length} prepared excerpts</strong> · green, numbered in model input order</li>
      <li><span className="graph-key returned-key" /> <strong>{returned.length - graph.context.length} other results</strong> · blue, returned by search</li>
      {showTrace && !contextOnly && <li><span className="graph-key" /> <strong>{candidates.length} additional retrieval passages</strong> · gray seeds, community samples, or linked candidates outside the results. Neighbors you expand also appear gray.</li>}
    </ul>
    <p>Thin gray lines show semantic similarity. Solid green lines show explicit links. Faded lines appeared when you explored neighbors.</p>
    <div className="graph-controls">
      <label><input type="checkbox" checked={contextOnly} onChange={event => {
        setContextOnly(event.target.checked); setPreview(undefined);
      }} /> Context only</label>
      <label><input type="checkbox" checked={showTrace && !contextOnly} disabled={contextOnly}
        onChange={event => { setShowTrace(event.target.checked); setPreview(undefined); }} /> Show retrieval trace</label>
    </div>
    <CommunityGraph nodes={mapNodes} edges={mapEdges} selectedId={selected} onSelect={setSelected}
      onHover={setPreview} visibleEdgeTypes={edgeTypes} showCameraControls />
    <p className="graph-preview">{hovered && <><strong>{hovered.title}</strong><br />{roles(hovered.id)}<br />{hovered.text.slice(0, 320)}</>}</p>
    <details>
      <summary>Browse passages and communities</summary>
      {showTrace && !contextOnly && graph.communities.map(({ id, label }) => <button type="button" key={id}
        aria-expanded={!collapsed.includes(id)} onClick={() => setCollapsed(current => current.includes(id)
          ? current.filter(item => item !== id) : [...current, id])}>{label}</button>)}
      <ol>{visible.map(node => <li key={node.id}><button type="button"
        onFocus={() => setPreview(node.id)} onBlur={() => setPreview(undefined)}
        onClick={() => setSelected(node.id)}>{handles.get(node.id)} {node.title}</button></li>)}</ol>
    </details>
    {passage && <article>
      <h3>{handles.get(passage.id)} {passage.title}</h3>
      <p>{roles(passage.id)}</p>
      <p>{passage.text}</p>
      <a href={passage.url + (passage.anchor ? '#' + passage.anchor : '')} target="_blank" rel="noopener noreferrer">Open source</a>
      {!contextOnly && <button type="button" disabled={loading || expanded.includes(passage.id)}
        onClick={() => void expand(passage.id)}>{expanded.includes(passage.id) ? 'Neighbors loaded' : 'Expand neighbors'}</button>}
    </article>}
    {error && <p role="alert">{error}</p>}
  </section>;
}

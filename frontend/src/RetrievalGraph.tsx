import { useEffect, useRef, useState } from 'react';
import cytoscape, { type Core } from 'cytoscape';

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
  const container = useRef<HTMLDivElement>(null);
  const canvas = useRef<Core | null>(null);
  const [preview, setPreview] = useState<string>();
  const [selected, setSelected] = useState<string>();
  const [contextOnly, setContextOnly] = useState(false);
  const [showTrace, setShowTrace] = useState(false);
  const [collapsed, setCollapsed] = useState<string[]>([]);
  const [extra, setExtra] = useState<Neighborhood>({ nodes: [], edges: [] });
  const [expanded, setExpanded] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const handles = new Map(graph.context.map(({ id, handle }) => [id, handle]));
  const nodes = [...new Map([...graph.nodes, ...extra.nodes].map(node => [node.id, node])).values()];
  const visible = contextOnly
    ? graph.context.flatMap(({ id }) => nodes.filter(node => node.id === id))
    : nodes.filter(node => (showTrace || returned.includes(node.id) || extra.nodes.some(extraNode => extraNode.id === node.id))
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

  useEffect(() => {
    if (!container.current) return;
    const included = new Set(visible.map(node => node.id));
    const cy = cytoscape({
      container: container.current,
      elements: [
        ...(contextOnly || !showTrace ? [] : graph.communities.map(({ id, label }) => ({
          data: { id: 'community:' + id, label: (collapsed.includes(id) ? '+ ' : '') + label, community: id },
          classes: 'community',
        }))),
        ...visible.map(({ id, title }) => ({
          data: { id, label: handles.has(id) ? handles.get(id) : title.slice(0, 28),
            parent: showTrace && !contextOnly && graph.memberships[id] ? 'community:' + graph.memberships[id] : undefined },
          classes: handles.has(id) ? 'context' : returned.includes(id) ? 'returned' : '',
        })),
        ...[...new Map([...extra.edges.map(edge => ({ ...edge, explored: true })),
          ...graph.edges.map(edge => ({ ...edge, explored: false }))]
          .map(edge => [JSON.stringify([edge.source, edge.target, edge.type]), edge])).values()]
          .filter(edge => included.has(edge.source) && included.has(edge.target))
          .map(edge => ({
            data: { source: edge.source, target: edge.target },
            classes: (edge.explored ? 'explored ' : '') + (edge.type === 'semantic_similarity' ? 'semantic' : 'explicit'),
          })),
      ],
      layout: { name: 'cose', animate: false, randomize: false, padding: 32 },
      minZoom: 0.1,
      maxZoom: 3,
      style: [
        { selector: 'node', style: { label: 'data(label)', 'font-size': 12, width: 36, height: 36, 'background-color': '#64748b' } },
        { selector: '.community', style: { 'background-opacity': 0.12, 'border-width': 1,
          'border-color': '#64748b', 'text-valign': 'top', 'color': '#9a3412', 'font-size': 14, 'font-weight': 'bold', padding: '16px' } },
        { selector: '.returned', style: { 'background-color': '#2563eb' } },
        { selector: '.context', style: { 'background-color': '#047857', 'border-color': '#064e3b', 'border-width': 3 } },
        { selector: 'edge', style: { width: 2, 'curve-style': 'bezier', 'line-color': '#475569' } },
        { selector: '.explicit', style: { 'target-arrow-shape': 'triangle', 'target-arrow-color': '#475569' } },
        { selector: '.semantic', style: { 'line-style': 'dashed' } },
        { selector: '.explored', style: { opacity: 0.35 } },
      ],
    });
    canvas.current = cy;
    cy.on('mouseover', 'node', event => setPreview(event.target.id()));
    cy.on('mouseout', 'node', () => setPreview(undefined));
    cy.on('tap', 'node', event => {
      const community = event.target.data('community');
      if (community) setCollapsed(current => current.includes(community)
        ? current.filter(id => id !== community) : [...current, community]);
      else setSelected(event.target.id());
    });
    return () => { canvas.current = null; cy.destroy(); };
  }, [graph, extra, collapsed, contextOnly, showTrace, returned]);

  function zoom(factor: number) {
    const cy = canvas.current;
    if (cy) cy.zoom({ level: cy.zoom() * factor, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } });
  }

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
    } catch (failure) {
      setError(String(failure));
    } finally {
      setLoading(false);
    }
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
    <p>Dashed lines show semantic similarity. Arrows show explicit links. Faded lines appeared when you explored neighbors.</p>
    <div className="graph-controls">
      <label><input type="checkbox" checked={contextOnly} onChange={event => {
        setContextOnly(event.target.checked); setPreview(undefined);
      }} /> Context only</label>
      <label><input type="checkbox" checked={showTrace && !contextOnly} disabled={contextOnly}
        onChange={event => { setShowTrace(event.target.checked); setPreview(undefined); }} /> Show retrieval trace</label>
      <button type="button" onClick={() => zoom(1.3)}>Zoom in</button>
      <button type="button" onClick={() => zoom(1 / 1.3)}>Zoom out</button>
      <button type="button" onClick={() => canvas.current?.fit(undefined, 32)}>Fit graph</button>
    </div>
    <div ref={container} className="retrieval-canvas" aria-hidden="true" />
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

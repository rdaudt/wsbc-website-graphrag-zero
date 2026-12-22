import Graph from 'graphology';

export type GraphNode = {
  id: string;
  label: string;
  node_type: string;
  community_id: string;
  community_label: string;
  x: number;
  y: number;
  color?: string;
  size?: number;
};
export type GraphEdge = { source: string; target: string; type: string; weight?: number; color?: string; size?: number };
export type GraphCommunity = { id: string; label: string; size: number; parent_id: string | null; depth: number };
export type GraphMap = { nodes: GraphNode[]; edges: GraphEdge[]; communities: GraphCommunity[] };

export function communityColor(index: number): string {
  const hue = (index * 137.508 + 190) % 360;
  const saturation = 0.75;
  const lightness = [0.62, 0.72, 0.54][index % 3];
  const channel = (offset: number) => {
    const k = (offset + hue / 30) % 12;
    const value = lightness - saturation * Math.min(lightness, 1 - lightness)
      * Math.max(-1, Math.min(k - 3, 9 - k, 1));
    return Math.round(255 * value).toString(16).padStart(2, '0');
  };
  return `#${channel(0)}${channel(8)}${channel(4)}`;
}

export function toGraphology(nodes: GraphNode[], edges: GraphEdge[]): Graph {
  const graph = new Graph({ multi: true });
  const counts = new Map<string, number>();
  const ids = new Set<string>();
  nodes.forEach(node => {
    if (!node.id || ids.has(node.id)) throw new Error(`Duplicate graph node id: ${node.id}`);
    if (!node.community_id || !Number.isFinite(node.x) || !Number.isFinite(node.y)) {
      throw new Error(`Graph node ${node.id} is missing a community or position.`);
    }
    ids.add(node.id);
    counts.set(node.community_id, (counts.get(node.community_id) ?? 0) + 1);
  });
  const rank = new Map([...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([id], index) => [id, index]));
  nodes.forEach(node => graph.addNode(node.id, {
    label: node.label,
    community: node.community_id,
    communityLabel: node.community_label,
    x: node.x,
    y: node.y,
    color: node.color ?? communityColor(rank.get(node.community_id) ?? 0),
    size: node.size ?? 3,
  }));
  edges.forEach((edge, index) => {
    if (!ids.has(edge.source) || !ids.has(edge.target)) {
      throw new Error(`Graph edge ${index} points to a missing node.`);
    }
    graph.addEdge(edge.source, edge.target, {
      type: edge.type,
      weight: edge.weight ?? 1,
      color: edge.color ?? (edge.type === 'semantic_similarity' ? '#98a2b355' : '#596a7a88'),
      size: edge.size ?? (edge.type === 'semantic_similarity' ? 0.45 : 0.8),
    });
  });
  graph.updateEachNodeAttributes((id, attributes) => ({
    ...attributes,
    size: attributes.size ?? Math.min(12, 1 + Math.sqrt(graph.degree(id)) * 0.6),
  }));
  return graph;
}


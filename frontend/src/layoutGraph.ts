import Graph from 'graphology';
import forceAtlas2 from 'graphology-layout-forceatlas2';
import type { GraphMap } from './graphData';

export function layoutGraph(map: GraphMap): GraphMap {
  const graph = new Graph({ multi: true });
  const groups = new Map<string, GraphMap['nodes']>();
  map.nodes.forEach(node => {
    if (!groups.has(node.community_id)) groups.set(node.community_id, []);
    groups.get(node.community_id)!.push(node);
  });
  const ordered = [...groups].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
  let placed = 0;
  ordered.forEach(([community, members], index) => {
    const radius = 10 * Math.sqrt(placed + members.length / 2);
    const angle = index * 2.39996;
    members.sort((a, b) => a.id.localeCompare(b.id)).forEach((node, item) => {
      const innerRadius = 5 * Math.sqrt(item);
      graph.addNode(node.id, {
        x: radius * Math.cos(angle) + innerRadius * Math.cos(item * 2.39996),
        y: radius * Math.sin(angle) + innerRadius * Math.sin(item * 2.39996),
        community,
      });
    });
    placed += members.length;
  });
  map.edges.forEach((edge, index) => {
    const internal = graph.getNodeAttribute(edge.source, 'community') === graph.getNodeAttribute(edge.target, 'community');
    graph.addEdgeWithKey(`edge-${index}`, edge.source, edge.target, { weight: internal ? 4 : 0.05 });
  });
  forceAtlas2.assign(graph, {
    iterations: 300,
    getEdgeWeight: 'weight',
    settings: { ...forceAtlas2.inferSettings(graph), barnesHutOptimize: graph.order > 1000,
      edgeWeightInfluence: 1, gravity: 0.3, scalingRatio: 2 },
  });
  return { ...map, nodes: map.nodes.map(node => ({ ...node,
    x: Math.round(graph.getNodeAttribute(node.id, 'x') * 100) / 100,
    y: Math.round(graph.getNodeAttribute(node.id, 'y') * 100) / 100,
  })) };
}

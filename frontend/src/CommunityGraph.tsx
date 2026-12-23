import { useEffect, useMemo } from 'react';
import type { Attributes } from 'graphology-types';
import type Sigma from 'sigma';
import type { PrimitivesDeclaration, SigmaOptions } from 'sigma/types';
import { SigmaContainer, useRegisterEvents, useSigma } from '@react-sigma/core';
import { bindWebGLLayer, createContoursProgram } from '@sigma/layer-webgl';
import { layerPlain, pathCurved } from 'sigma/rendering';
import { toGraphology, type GraphEdge, type GraphNode } from './graphData';
import '@react-sigma/core/lib/style.css';

const DEPTH_LAYERS = ['communities', 'edges', 'topEdges', 'nodes', 'topNodes'] as const;
const PRIMITIVES = { depthLayers: DEPTH_LAYERS, edges: { paths: [pathCurved()], layers: [layerPlain()] } };
const OPTIONS: Partial<SigmaOptions<Attributes, Attributes, Attributes, unknown, unknown, unknown,
  typeof PRIMITIVES>> = {
  primitives: PRIMITIVES,
  settings: { itemSizesReference: 'screen', minEdgeThickness: 0.4, labelRenderedSizeThreshold: 7,
    enableEdgeEvents: false },
  styles: {
    nodes: [
      { color: { attribute: 'color' }, size: { attribute: 'size' }, label: { attribute: 'label' },
        labelColor: '#17212b', depth: 'nodes' },
      { whenState: 'isHovered', then: { labelColor: '#111827', labelVisibility: 'visible', depth: 'topNodes' } },
    ],
    edges: [{ color: { attribute: 'color' }, size: { attribute: 'size' }, path: 'curved', curvature: 0.25 } as object],
  },
};
const MAX_CONTOURS = 12;

function CommunityContours() {
  const sigma = useSigma() as unknown as Sigma<Attributes, Attributes, Attributes,
    unknown, unknown, unknown, typeof PRIMITIVES>;
  useEffect(() => {
    const graph = sigma.getGraph();
    const grouped = new Map<string, string[]>();
    graph.forEachNode((id, attrs) => {
      const community = String(attrs.community);
      if (!grouped.has(community)) grouped.set(community, []);
      grouped.get(community)!.push(id);
    });
    const largest = [...grouped.values()].sort((a, b) => b.length - a.length).slice(0, MAX_CONTOURS);
    const cleanups = largest.map(ids => {
      const color = String(graph.getNodeAttribute(ids[0], 'color'));
      return bindWebGLLayer('communities', sigma, createContoursProgram(ids, {
        radius: 30,
        levels: [{ color: `${color}18`, threshold: 0.4 }, { color: `${color}30`, threshold: 0.8 }],
        border: { color: `${color}99`, thickness: 2 },
      }));
    });
    return () => cleanups.forEach(cleanup => cleanup());
  }, [sigma]);
  return null;
}

function GraphEvents({ onSelect, onHover }: {
  onSelect: (id: string) => void;
  onHover?: (id?: string) => void;
}) {
  const register = useRegisterEvents();
  useEffect(() => {
    register({
      clickNode: ({ node }) => onSelect(node),
      enterNode: ({ node }) => onHover?.(node),
      leaveNode: () => onHover?.(undefined),
    });
  }, [register, onSelect, onHover]);
  return null;
}

function CameraControls() {
  const sigma = useSigma();
  return <div className="map-camera-controls" aria-label="Map camera controls">
    <button type="button" aria-label="Zoom in" onClick={() => void sigma.getCamera().zoomIn({ duration: 180 })}>+</button>
    <button type="button" aria-label="Zoom out" onClick={() => void sigma.getCamera().zoomOut({ duration: 180 })}>−</button>
    <button type="button" onClick={() => void sigma.getCamera().reset({ duration: 250 })}>Fit graph</button>
  </div>;
}

function FocusNode({ id }: { id: string }) {
  const sigma = useSigma();
  useEffect(() => {
    if (!sigma.getGraph().hasNode(id)) return;
    const attrs = sigma.getGraph().getNodeAttributes(id);
    const framed = sigma.graphToFramedGraph({ x: Number(attrs.x), y: Number(attrs.y) });
    const camera = sigma.getCamera();
    void camera.animate({ x: framed.x, y: framed.y, ratio: Math.min(camera.ratio, 0.1) }, { duration: 300 });
  }, [sigma, id]);
  return null;
}

export function CommunityGraph({ nodes, edges, selectedId, onSelect, onHover, visibleEdgeTypes, showCameraControls }: {
  nodes: GraphNode[];
  edges: GraphEdge[];
  selectedId?: string;
  onSelect: (id: string) => void;
  onHover?: (id?: string) => void;
  visibleEdgeTypes: Set<string>;
  showCameraControls?: boolean;
}) {
  const graphNodes = useMemo(() => selectedId
    ? nodes.map(node => node.id === selectedId ? { ...node, x: node.x, y: node.y } : node) : nodes,
  [nodes, selectedId]);
  const graphEdges = useMemo(() => edges.filter(edge => visibleEdgeTypes.has(edge.type)), [edges, visibleEdgeTypes]);
  const graph = useMemo(() => toGraphology(graphNodes, graphEdges), [graphNodes, graphEdges]);
  useEffect(() => {
    if (!selectedId || !graph.hasNode(selectedId)) return;
    graph.setNodeAttribute(selectedId, 'size', 10);
  }, [graph, selectedId]);
  return <SigmaContainer graph={graph} options={OPTIONS} className="community-map" style={{ background: '#f8faf9' }}>
    <CommunityContours />
    <GraphEvents onSelect={onSelect} onHover={onHover} />
    {showCameraControls && <CameraControls />}
    {selectedId && <FocusNode id={selectedId} />}
  </SigmaContainer>;
}

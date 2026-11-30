"use client";

import { useI18n } from "./locale-provider";
import { memo, useMemo, useEffect } from "react";
import {
  ReactFlow,
  Background,
  Controls,
  MiniMap,
  Handle,
  Position,
  MarkerType,
  useReactFlow,
  useNodesInitialized,
  type NodeProps,
  type Node,
  type Edge,
} from "@xyflow/react";
import {
  Box,
  Braces,
  FileCode2,
  Folder,
  GitBranch,
  ArrowUpRight,
} from "lucide-react";
import type { GraphData, GraphNode, GraphEdge } from "@/lib/api";
import "@xyflow/react/dist/style.css";

const tones = ["mint", "blue", "violet", "amber", "rose"];
function tone(name: string) {
  let hash = 0;
  for (const c of name) hash += c.charCodeAt(0);
  return tones[hash % tones.length];
}
type RepoNode = Node<
  { item: GraphNode; tone: string; selectedNode: boolean },
  "repo"
>;
const RepoGraphNode = memo(function RepoGraphNode({
  data,
}: NodeProps<RepoNode>) {
  const { t } = useI18n();
  const { item } = data;
  const Icon = ["module", "component"].includes(item.kind)
    ? Box
    : item.kind === "file"
      ? FileCode2
      : Braces;
  return (
    <div
      className={`repo-graph-node tone-${data.tone} ${data.selectedNode ? "is-selected" : ""}`}
    >
      <Handle type="target" position={Position.Top} />
      <div className="graph-node-top">
        <span className="node-icon">
          <Icon size={18} />
        </span>
        <span className="node-kind">
          {item.kind === "component"
            ? item.component_type.toUpperCase()
            : item.kind === "module"
              ? "MODULE"
              : item.kind === "file"
                ? "SOURCE FILE"
                : item.kind.toUpperCase()}
        </span>
        <ArrowUpRight size={14} className="node-open" />
      </div>
      <div className="graph-node-name">{item.name}</div>
      <div className="graph-node-path">
        {["module", "component"].includes(item.kind)
          ? t("{0} 个文件 · {1} 个符号", {
              0: item.file_count,
              1: item.symbol_count,
            })
          : item.file_path}
      </div>
      <div className="graph-node-bottom">
        <span>
          <span className="tiny-dot" />
          {item.kind === "component"
            ? t("语义推断 · 有源码依据")
            : t("源码可定位")}
        </span>
        <span>
          {["module", "component"].includes(item.kind)
            ? t("展开成员")
            : `L${item.range.start_line}`}
        </span>
      </div>
      <Handle type="source" position={Position.Bottom} />
    </div>
  );
});
const nodeTypes = { repo: RepoGraphNode };
function flowPositions(
  graph: GraphData,
  entry?: string,
): Record<string, { x: number; y: number }> {
  if (!entry) return {};
  const depth = new Map([[entry, 0]]);
  const queue = [entry];
  while (queue.length) {
    const current = queue.shift()!;
    for (const edge of graph.edges) {
      if (edge.source_id === current && !depth.has(edge.target_id)) {
        depth.set(edge.target_id, depth.get(current)! + 1);
        queue.push(edge.target_id);
      }
    }
  }
  const counts = new Map<number, number>();
  return Object.fromEntries(
    graph.nodes.map((node) => {
      const rank = depth.get(node.id) || 0;
      const column = counts.get(rank) || 0;
      counts.set(rank, column + 1);
      return [node.id, { x: column * 285, y: rank * 190 }];
    }),
  );
}
function FitCanvas() {
  const { fitView } = useReactFlow();
  const initialized = useNodesInitialized();
  useEffect(() => {
    if (!initialized) return;
    const canvas = document.querySelector(".graph-frame");
    if (!canvas) return;
    const observer = new ResizeObserver(() => {
      void fitView({ padding: 0.12, maxZoom: 1 });
    });
    observer.observe(canvas);
    return () => observer.disconnect();
  }, [fitView, initialized]);
  return null;
}

export default function GraphCanvas({
  graph,
  selected,
  onSelect,
  onExpand,
  onEdge,
  layoutKey,
  entryNodeId,
}: {
  graph: GraphData;
  selected: string;
  onSelect: (n: GraphNode) => void;
  onExpand: (n: GraphNode) => void;
  onEdge: (e: GraphEdge) => void;
  layoutKey: string;
  entryNodeId?: string;
}) {
  const { t } = useI18n();
  const positions = useMemo(
    () => flowPositions(graph, entryNodeId),
    [graph, entryNodeId],
  );
  const nodes: RepoNode[] = useMemo(
    () =>
      graph.nodes.map((item, index) => ({
        id: item.id,
        type: "repo",
        position: positions[item.id] || {
          x: (index % 3) * 290,
          y: Math.floor(index / 3) * 188,
        },
        data: {
          item,
          tone: tone(item.module),
          selectedNode: item.id === selected,
        },
        ariaLabel: t("{0}，{1}，按回车选择", { 0: item.name, 1: item.kind }),
        style: { width: 248 },
      })),
    [graph.nodes, selected, positions, t],
  );
  const edges: Edge[] = useMemo(
    () =>
      graph.edges.map((e) => ({
        id: e.id,
        source: e.source_id,
        target: e.target_id,
        type: "smoothstep",
        label:
          (
            {
              calls: t("候选调用"),
              imports: t("源码导入"),
              contains: t("包含"),
              inherits: t("继承"),
              depends_on: t("组件依赖"),
              reads_from: t("读取"),
              writes_to: t("写入"),
              serves: t("提供服务"),
              publishes: t("发布"),
              subscribes: t("订阅"),
            } as Record<string, string>
          )[e.kind] || e.kind,
        style: {
          stroke: e.status === "inferred" ? "#b9a0e5" : "#596574",
          strokeWidth: 1.25,
          strokeDasharray: e.status === "inferred" ? "5 5" : undefined,
        },
        labelStyle: { fill: "#9ca9b6", fontSize: 11 },
        labelBgStyle: { fill: "#14191e" },
        markerEnd: { type: MarkerType.ArrowClosed, color: "#697787" },
        interactionWidth: 22,
      })),
    [graph.edges, t],
  );
  return (
    <div className="graph-frame">
      <div className="canvas-caption">
        <GitBranch size={14} />
        <span>
          {entryNodeId
            ? "ENTRY CALL TRACE"
            : graph.level <= 1
              ? graph.nodes.some((node) => node.kind === "component")
                ? "SEMANTIC SYSTEM MAP"
                : "DIRECTORY DEPENDENCIES"
              : graph.level === 2
                ? "SOURCE FILES"
                : "SYMBOL EXPLORER"}
        </span>
        <i />
        <span>
          {graph.nodes.length} {t(" 个节点")}
        </span>
      </div>
      <ReactFlow
        key={layoutKey}
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.12, maxZoom: 0.95 }}
        minZoom={0.18}
        maxZoom={1.6}
        nodesDraggable
        nodesConnectable={false}
        onNodeClick={(_, n) => onSelect(n.data.item as GraphNode)}
        onNodeDoubleClick={(_, n) => onExpand(n.data.item as GraphNode)}
        onEdgeClick={(_, edge) => {
          const item = graph.edges.find((e) => e.id === edge.id);
          if (item) onEdge(item);
        }}
        colorMode="dark"
        ariaLabelConfig={{
          "controls.ariaLabel": t("图谱控制"),
          "controls.zoomIn.ariaLabel": t("放大"),
          "controls.zoomOut.ariaLabel": t("缩小"),
          "controls.fitView.ariaLabel": t("适应画布"),
          "minimap.ariaLabel": t("图谱缩略图"),
        }}
      >
        <FitCanvas />
        <Background color="#343c46" gap={22} size={1} />
        <Controls showInteractive={false} />
        <MiniMap
          nodeColor={(n) => (n.id === selected ? "#9ee5bd" : "#465360")}
          maskColor="rgba(16,18,21,.7)"
          pannable
          zoomable
        />
      </ReactFlow>
      <div className="graph-legend">
        {!graph.nodes.some((node) => node.kind === "component") && (
          <span>
            <i className="line-sample" />
            {t("源码导入 / 包含")}
          </span>
        )}
        <span>
          <i className="line-sample inferred" />
          {graph.nodes.some((node) => node.kind === "component")
            ? t("语义依赖与联系 · 推断")
            : t("推断调用")}
        </span>
        <span className="graph-hint">{t("双击节点深入探索")}</span>
      </div>
    </div>
  );
}

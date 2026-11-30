"use client";

import { useI18n } from "./locale-provider";
import { useDeferredValue, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import { FileCode2, GitBranch, Search } from "lucide-react";
import {
  api,
  type EntryPoints,
  type Flow,
  type Trace,
  type GraphData,
} from "@/lib/api";
import { ErrorState, EmptyState, StatusBadge } from "./evidence-drawer";
import { nodeLocation } from "./related-links";
import type { PanelProps } from "./content-panels";

const GraphCanvas = dynamic(() => import("./graph-canvas"), { ssr: false });

export default function FlowExplorer({
  sid,
  navigate,
  openEvidence,
}: PanelProps) {
  const { t } = useI18n();
  const params = useSearchParams();
  const entry = params.get("entry") || "";
  const component = params.get("component") || "";
  const depth = Math.max(1, Math.min(8, Number(params.get("depth")) || 4));
  const [query, setQuery] = useState("");
  const [cursor, setCursor] = useState(0);
  const search = useDeferredValue(query);
  const flows = useQuery({
    queryKey: ["flows", sid],
    queryFn: () => api<Flow[]>(`/snapshots/${sid}/flows`),
  });
  const entries = useQuery({
    queryKey: ["entries", sid, search, component, cursor],
    queryFn: () =>
      api<EntryPoints>(
        `/snapshots/${sid}/entrypoints?${new URLSearchParams({ q: search, component_id: component, cursor: String(cursor), limit: "30" })}`,
      ),
  });
  const trace = useQuery({
    queryKey: ["trace", sid, entry, depth],
    queryFn: () =>
      api<Trace>(
        `/snapshots/${sid}/flows/trace?entry_node_id=${encodeURIComponent(entry)}&depth=${depth}&node_limit=60`,
      ),
    enabled: !!entry,
  });
  const flow =
    flows.data?.find((f) => f.id === params.get("flow")) ||
    flows.data?.find((f) => f.flow_kind === "business_flow");
  const graph: GraphData | undefined = trace.data
    ? {
        ...trace.data,
        view: "code",
        level: 3,
        total_nodes: trace.data.nodes.length,
        warnings: trace.data.limitations,
        nodes: trace.data.nodes,
        truncated: trace.data.truncated,
      }
    : undefined;
  return (
    <div className="flow-page">
      <aside className="flow-list entry-list">
        <div className="section-label">{t("指定入口追踪")}</div>
        <label className="entry-search">
          <Search size={14} />
          <input
            aria-label={t("搜索流程入口")}
            placeholder={t("函数名或路径…")}
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setCursor(0);
            }}
          />
        </label>
        {component && (
          <button
            className="text-button"
            onClick={() => {
              setCursor(0);
              navigate({ component: "" });
            }}
          >
            {t("清除组件范围")}
          </button>
        )}
        <p className="muted">
          {entries.data?.total ?? "…"} {t(" 个函数 · 入口类型为候选")}
        </p>
        {entries.isError ? (
          <ErrorState
            error={entries.error}
            retry={() => void entries.refetch()}
          />
        ) : (
          entries.data?.items.map((item) => (
            <button
              className={entry === item.node_id ? "active" : ""}
              key={item.node_id}
              onClick={() =>
                navigate({
                  entry: item.node_id,
                  flow: "",
                  node: item.node_id,
                  evidence: "",
                })
              }
            >
              <GitBranch size={16} />
              <span>
                {item.name}
                <small>
                  {item.kind} · {item.file_path}
                </small>
              </span>
            </button>
          ))
        )}
        {entries.data && !entries.data.total && (
          <p className="muted">{t("没有匹配的函数，请修改搜索条件。")}</p>
        )}
        <div className="compact-pagination">
          <button
            disabled={!cursor}
            onClick={() => setCursor(Math.max(0, cursor - 30))}
          >
            {t("上一页")}
          </button>
          <span>{Math.floor(cursor / 30) + 1}</span>
          <button
            disabled={entries.data?.next_cursor == null}
            onClick={() => setCursor(entries.data!.next_cursor!)}
          >
            {t("下一页")}
          </button>
        </div>
        <div className="section-label">{t("已生成的业务导读")}</div>
        {flows.data
          ?.filter((f) => f.flow_kind === "business_flow")
          .map((f) => (
            <button
              key={f.id}
              className={!entry && flow?.id === f.id ? "active" : ""}
              onClick={() =>
                navigate({ entry: "", flow: f.id, node: "", evidence: "" })
              }
            >
              <GitBranch size={16} />
              <span>
                {f.name}
                <small>
                  {t("业务抽象 · ")}
                  {f.narrative_steps?.length} {t(" 步")}
                </small>
              </span>
            </button>
          ))}
      </aside>
      <div className="flow-content scroll-page">
        {entry ? (
          trace.isPending ? (
            <div className="skeleton-page" />
          ) : trace.isError ? (
            <ErrorState
              error={trace.error}
              retry={() => void trace.refetch()}
            />
          ) : (
            trace.data &&
            graph && (
              <>
                <div className="eyebrow">ENTRY TRACE</div>
                <h1>{trace.data.name}</h1>
                <div className="flow-title-meta">
                  <StatusBadge status="inferred" />
                  <span>
                    {t("静态调用候选 · ")}
                    {trace.data.nodes.length} {t(" 个节点")}
                  </span>
                </div>
                <p className="flow-description">{trace.data.description}</p>
                <div className="trace-controls">
                  <label>
                    {t("展开深度")}{" "}
                    <select
                      aria-label={t("流程展开深度")}
                      value={depth}
                      onChange={(e) => navigate({ depth: e.target.value })}
                    >
                      {[1, 2, 3, 4, 5, 6, 7, 8].map((d) => (
                        <option key={d} value={d}>
                          {d} {t(" 层")}
                        </option>
                      ))}
                    </select>
                  </label>
                  <button
                    className="button"
                    onClick={() =>
                      openEvidence(trace.data!.entry.evidence_ids[0])
                    }
                  >
                    <FileCode2 size={14} />
                    {t("入口源码")}
                  </button>
                </div>
                <div className="trace-canvas">
                  <GraphCanvas
                    graph={graph}
                    selected={params.get("node") || entry}
                    onSelect={(node) =>
                      navigate({ node: node.id, evidence: "" })
                    }
                    onExpand={(node) => navigate(nodeLocation(node))}
                    onEdge={(edge) => openEvidence(edge.evidence_ids[0])}
                    layoutKey={`${sid}-${entry}-${depth}`}
                    entryNodeId={entry}
                  />
                </div>
                {trace.data.truncated && (
                  <p className="notice">
                    {t(
                      "当前子图已截断，详细边界如下。可以提高深度，或从边界节点继续追踪。",
                    )}
                  </p>
                )}
                <div className="trace-relations" aria-label={t("调用关系列表")}>
                  {trace.data.steps.map((step) => (
                    <div key={step.edge.id} className="trace-relation">
                      <strong>
                        {step.source.name} → {step.target.name}
                      </strong>
                      <small>
                        {step.source.file_path} → {step.target.file_path}
                      </small>
                      <div className="related-actions">
                        <button
                          onClick={() =>
                            openEvidence(step.edge.evidence_ids[0])
                          }
                        >
                          {t("核对调用点")}
                        </button>
                        {step.target.kind === "function" && (
                          <button
                            onClick={() =>
                              navigate({
                                entry: step.target.id,
                                node: step.target.id,
                                evidence: "",
                              })
                            }
                          >
                            {t("从目标继续")}
                          </button>
                        )}
                        <button
                          onClick={() =>
                            navigate({ node: step.target.id, evidence: "" })
                          }
                        >
                          {t("关联 Wiki")}
                        </button>
                      </div>
                    </div>
                  ))}
                  {!trace.data.steps.length && (
                    <p className="notice">
                      {t(
                        "此入口没有已解析的内部调用关系。可核对源码及下方未解析目标。",
                      )}
                    </p>
                  )}
                </div>
                {!!trace.data.boundaries.length && (
                  <section className="trace-boundaries">
                    <h3>{t("分析边界")}</h3>
                    {trace.data.boundaries.map((b) => (
                      <p key={b.node_id + b.reason}>
                        <strong>
                          {
                            trace.data!.nodes.find((n) => n.id === b.node_id)
                              ?.name
                          }
                        </strong>{" "}
                        · {b.detail}
                      </p>
                    ))}
                  </section>
                )}
                <p className="notice">{trace.data.limitations.join("；")}</p>
              </>
            )
          )
        ) : flows.isPending ? (
          <div className="skeleton-page" />
        ) : flows.isError ? (
          <ErrorState error={flows.error} />
        ) : flow ? (
          <>
            <div className="eyebrow">BUSINESS FLOW</div>
            <h1>{flow.name}</h1>
            <div className="flow-title-meta">
              <span className="badge uncertain">{t("业务流程推断")}</span>
              <span>{t("选择左侧函数可按入口追踪")}</span>
            </div>
            <p className="flow-description">{flow.description}</p>
            <div className="flow-steps">
              {flow.narrative_steps?.map((step) => (
                <div
                  className={`flow-step ${step.kind === "branch" ? "branch-step" : ""}`}
                  key={step.index}
                >
                  <div className="step-index">{step.index + 1}</div>
                  <div className="step-body">
                    <h3>{step.label}</h3>
                    <p>{step.detail}</p>
                    <button onClick={() => openEvidence(step.evidence_id)}>
                      <FileCode2 size={14} />
                      {t("核对原文与相关 Wiki")}
                    </button>
                    {!!step.next.length && (
                      <small className="flow-next">
                        {t("流向步骤 ")}
                        {step.next.map((n) => n + 1).join("、")}
                      </small>
                    )}
                  </div>
                </div>
              ))}
            </div>
            <p className="notice">{flow.limitations?.join("；")}</p>
          </>
        ) : (
          <EmptyState
            title={t("选择一个入口开始")}
            description={t(
              "可搜索当前快照中的任意函数，查看跨文件调用候选和源码证据。",
            )}
          />
        )}
      </div>
    </div>
  );
}

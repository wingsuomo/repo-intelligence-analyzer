"use client";

import { useI18n } from "./locale-provider";
import { useEffect, useState } from "react";
import { useQuery, useQueries } from "@tanstack/react-query";
import {
  Box,
  Braces,
  Check,
  CheckCheck,
  ChevronRight,
  Code2,
  Copy,
  FileCode2,
  GitBranch,
  Link2,
  ShieldCheck,
  X,
  Expand,
  Info,
} from "lucide-react";
import {
  api,
  type GraphNode,
  type GraphEdge,
  type Evidence,
  type Source,
} from "@/lib/api";
import RelatedLinks from "./related-links";

export function StatusBadge({ status }: { status?: string }) {
  const { t } = useI18n();
  return (
    <span
      className={`badge ${status === "inferred" ? "uncertain" : status === "unverified" ? "neutral" : "verified"}`}
    >
      <span className="badge-mark">
        {status === "inferred" ? "≈" : status === "unverified" ? "?" : "✓"}
      </span>
      {status === "inferred"
        ? t("推断关系")
        : status === "documented"
          ? t("文档声明")
          : status === "unverified"
            ? t("待验证")
            : t("源码已定位")}
    </span>
  );
}
export function EmptyState({
  title,
  description,
}: {
  title: string;
  description: string;
}) {
  return (
    <div className="empty-state">
      <Box size={28} />
      <h3>{title}</h3>
      <p>{description}</p>
    </div>
  );
}
export function ErrorState({
  error,
  retry,
}: {
  error: Error | null;
  retry?: () => void;
}) {
  const { t } = useI18n();
  return (
    <div className="error-state" role="alert">
      <Info size={20} />
      <p>{error?.message || t("请求失败")}</p>
      {retry && (
        <button className="button subtle" onClick={retry}>
          {t("重试")}
        </button>
      )}
    </div>
  );
}

export default function EvidenceDrawer({
  sid,
  nid,
  edge,
  evidenceId,
  onClose,
  onSelect,
  onExpand,
  navigate,
  openEvidence,
  notify,
}: {
  sid: string;
  nid: string;
  edge: GraphEdge | null;
  evidenceId: string;
  onClose: () => void;
  onSelect: (id: string) => void;
  onExpand: (n: GraphNode) => void;
  navigate: (changes: Record<string, string>) => void;
  openEvidence: (id: string) => void;
  notify: (text: string) => void;
}) {
  const { t } = useI18n();
  const [tab, setTab] = useState("details");
  const node = useQuery({
    queryKey: ["node", sid, nid],
    queryFn: () => api<GraphNode>(`/snapshots/${sid}/nodes/${nid}`),
    enabled: !!sid && !!nid,
  });
  const ids = edge?.evidence_ids || node.data?.evidence_ids || [];
  const eid = evidenceId || ids[0] || "";
  const evidenceItems = useQueries({
    queries: ids.slice(0, 4).map((id) => ({
      queryKey: ["evidence", sid, id],
      queryFn: () => api<Evidence>(`/snapshots/${sid}/evidence/${id}`),
      enabled: !!sid,
    })),
  });
  const evidence = useQuery({
    queryKey: ["evidence", sid, eid],
    queryFn: () => api<Evidence>(`/snapshots/${sid}/evidence/${eid}`),
    enabled: !!sid && !!eid,
  });
  const ev = evidence.data;
  const [sourceWindow, setSourceWindow] = useState({ eid: "", offset: 0 });
  const sourceOffset = sourceWindow.eid === eid ? sourceWindow.offset : 0;
  const sourceStart =
    Math.max(1, (ev?.range.start_line || 1) - 3) + sourceOffset;
  const source = useQuery({
    queryKey: ["source", sid, eid, sourceOffset],
    queryFn: () =>
      api<Source>(
        `/snapshots/${sid}/source?path=${encodeURIComponent(ev!.file_path)}&start_line=${sourceStart}&end_line=${sourceStart + 119}`,
      ),
    enabled: !!ev,
  });
  const neighbors = useQuery({
    queryKey: ["neighbors", sid, nid],
    queryFn: () =>
      api<{ nodes: GraphNode[]; edges: GraphEdge[] }>(
        `/snapshots/${sid}/neighbors/${nid}`,
      ),
    enabled: !!sid && !!nid,
  });
  useEffect(() => {
    setTab(evidenceId ? "source" : "details");
  }, [nid, evidenceId, edge?.id, sid]);
  const item = node.data;
  async function copy(text: string) {
    try {
      await navigator.clipboard.writeText(text);
      notify(t("已复制"));
    } catch {
      notify(t("浏览器不允许复制，请手动选择文本"));
    }
  }
  return (
    <aside className="evidence-drawer" aria-label={t("证据与源码详情")}>
      <div className="drawer-heading">
        <span>
          <ShieldCheck size={16} /> {t(" 证据与详情")}
        </span>
        <button
          className="icon-button"
          aria-label={t("关闭详情")}
          onClick={onClose}
        >
          <X size={16} />
        </button>
      </div>
      {!nid && !evidenceId ? (
        <EmptyState
          title={t("从一个节点开始")}
          description={t("选择模块或关系，查看职责、依赖和对应的源码证据。")}
        />
      ) : (
        <>
          <div className="drawer-identity">
            <div className="identity-icon">
              {edge ? (
                <Link2 size={23} />
              ) : item?.kind === "module" ? (
                <Box size={23} />
              ) : (
                <Braces size={23} />
              )}
            </div>
            <div className="eyebrow">
              {edge
                ? "RELATION"
                : item?.kind?.toUpperCase() || "SOURCE EVIDENCE"}
            </div>
            <h2>
              {edge
                ? edge.kind === "calls"
                  ? t("候选调用关系")
                  : edge.kind === "imports"
                    ? t("模块导入关系")
                    : edge.kind === "contains"
                      ? t("包含关系")
                      : t("组件关系 · ") + edge.kind
                : item?.name || ev?.file_path?.split("/").pop() || t("加载中…")}
            </h2>
            {(edge || item || ev) && (
              <StatusBadge
                status={edge?.status || item?.status || "source_verified"}
              />
            )}
          </div>
          <div className="drawer-tabs">
            {[
              ["details", t("概览")],
              ["source", t("源码")],
              ["relations", t("关联")],
            ].map(([id, label]) => (
              <button
                key={id}
                onClick={() => setTab(id)}
                className={tab === id ? "active" : ""}
              >
                {label}
              </button>
            ))}
          </div>
          <div className="drawer-body">
            {(node.isError || evidence.isError) && (
              <ErrorState
                error={(node.error || evidence.error) as Error}
                retry={() => {
                  void node.refetch();
                  void evidence.refetch();
                }}
              />
            )}
            {tab === "details" && (
              <>
                <section>
                  <h4>{t("模块说明")}</h4>
                  <p className="body-copy">
                    {edge
                      ? edge.reason ||
                        (edge.status === "inferred"
                          ? t(
                              "在源码中找到了调用点，并按作用域与导入绑定解析候选目标。动态派发和运行时条件尚未验证，因此保留为推断。",
                            )
                          : t(
                              "关系来自固定版本的语法结构或导入声明。下方证据可以定位到原始源码。",
                            ))
                      : item?.summary}
                  </p>
                </section>
                {item && ["module", "component"].includes(item.kind) && (
                  <div className="mini-stats">
                    <div>
                      <strong>{item.file_count}</strong>
                      <span>{t("源文件")}</span>
                    </div>
                    <div>
                      <strong>{item.symbol_count}</strong>
                      <span>{t("定义符号")}</span>
                    </div>
                    <div>
                      <strong>
                        {neighbors.data?.edges.filter((e) =>
                          [
                            "imports",
                            "depends_on",
                            "reads_from",
                            "writes_to",
                            "serves",
                            "publishes",
                            "subscribes",
                          ].includes(e.kind),
                        ).length || 0}
                      </strong>
                      <span>{t("关联依赖")}</span>
                    </div>
                  </div>
                )}
                <section>
                  <h4>
                    {t("源码证据 ")}
                    <span>{ids.length}</span>
                  </h4>
                  {ids.slice(0, 4).map((id, i) => (
                    <button
                      className={`evidence-card ${eid === id ? "selected" : ""}`}
                      key={id}
                      onClick={() => {
                        openEvidence(id);
                        setTab("source");
                      }}
                    >
                      <FileCode2 size={16} />
                      <span>
                        {evidenceItems[i]?.data?.file_path || t("读取证据…")}
                        <small>
                          {evidenceItems[i]?.data
                            ? `L${evidenceItems[i].data!.range.start_line}–${evidenceItems[i].data!.range.end_line}`
                            : t("证据 {0}", { 0: i + 1 })}{" "}
                          <span>{t("固定 Commit")}</span>
                        </small>
                      </span>
                      <ChevronRight size={14} />
                    </button>
                  ))}
                </section>
                <div className="evidence-note">
                  <ShieldCheck size={16} />
                  <p>
                    {t(
                      "源码定位与结论验证分别记录。文件存在，并不自动证明运行时行为。",
                    )}
                  </p>
                </div>
                {item && (
                  <button
                    className="button full"
                    onClick={() => onExpand(item)}
                  >
                    <Expand size={15} />
                    {["module", "component"].includes(item.kind)
                      ? t("展开成员文件")
                      : item.kind === "file"
                        ? t("查看定义符号")
                        : t("查看所在文件")}
                  </button>
                )}
              </>
            )}
            {tab === "source" && (
              <>
                <section className="source-meta">
                  <h4>
                    <FileCode2 size={14} /> {ev?.file_path || t("读取源码…")}
                  </h4>
                  <div>
                    <span className="mono">
                      {source.data?.commit_sha.slice(0, 8)}
                    </span>
                    <button
                      className="icon-button"
                      aria-label={t("复制源码")}
                      onClick={() => void copy(source.data?.content || "")}
                    >
                      <Copy size={14} />
                    </button>
                  </div>
                </section>
                {source.isError ? (
                  <ErrorState error={source.error} />
                ) : source.data ? (
                  <div
                    className="source-code"
                    role="region"
                    aria-label={t("固定版本源码")}
                  >
                    <code>
                      {source.data.content.split("\n").map((line, i) => {
                        const number = i + source.data!.start_line;
                        return (
                          <div
                            key={number}
                            className={
                              ev &&
                              number >= ev.range.start_line &&
                              number <= ev.range.end_line
                                ? "highlight-line"
                                : ""
                            }
                          >
                            <span className="line-number">{number}</span>
                            <span>{line || " "}</span>
                          </div>
                        );
                      })}
                    </code>
                  </div>
                ) : (
                  <div className="skeleton-block" />
                )}
                <p className="source-footer">
                  {t("只读源码 · ")}
                  {source.data?.total_lines || "—"}{" "}
                  {t(" 行 · SHA-256 证据校验")}
                </p>
                {source.data && (
                  <div className="compact-pagination">
                    <button
                      disabled={sourceStart <= 1}
                      onClick={() =>
                        setSourceWindow({
                          eid,
                          offset: sourceOffset - Math.min(120, sourceStart - 1),
                        })
                      }
                    >
                      {t("上一段")}
                    </button>
                    <span>
                      L{source.data.start_line}–{source.data.end_line}
                    </span>
                    <button
                      disabled={source.data.end_line >= source.data.total_lines}
                      onClick={() =>
                        setSourceWindow({ eid, offset: sourceOffset + 120 })
                      }
                    >
                      {t("下一段")}
                    </button>
                  </div>
                )}
                {sourceOffset !== 0 && (
                  <button
                    className="text-button"
                    onClick={() => setSourceWindow({ eid, offset: 0 })}
                  >
                    {t("返回引用行")}
                  </button>
                )}
              </>
            )}
            {tab === "relations" && (
              <>
                <h4>{t("上游 / 下游")}</h4>
                {neighbors.data?.edges
                  .filter((e) => e.kind !== "contains")
                  .map((e) => {
                    const id = e.source_id === nid ? e.target_id : e.source_id;
                    const target = neighbors.data?.nodes.find(
                      (n) => n.id === id,
                    );
                    return (
                      <button
                        className="relation-row"
                        key={e.id}
                        onClick={() => onSelect(id)}
                      >
                        <GitBranch size={16} />
                        <span>
                          {target?.name}
                          <small>
                            {e.source_id === nid ? t("下游") : t("上游")} ·{" "}
                            {e.kind}
                          </small>
                        </span>
                        <StatusBadge status={e.status} />
                      </button>
                    );
                  })}
                {!neighbors.data?.edges.some((e) => e.kind !== "contains") && (
                  <p className="muted">
                    {t(
                      "此节点没有解析出的跨实体依赖。可以展开父模块继续探索。",
                    )}
                  </p>
                )}
              </>
            )}
            {item?.kind === "function" && (
              <button
                className="button full"
                onClick={() =>
                  navigate({
                    page: "flows",
                    entry: item.id,
                    flow: "",
                    component: "",
                    node: item.id,
                    evidence: "",
                  })
                }
              >
                {t("从此函数追踪流程")}
              </button>
            )}
            {item?.kind === "component" && (
              <button
                className="button full"
                onClick={() =>
                  navigate({
                    page: "flows",
                    component: item.id,
                    entry: "",
                    flow: "",
                    node: "",
                    evidence: "",
                  })
                }
              >
                {t("选择此组件的入口")}
              </button>
            )}
            {(nid || eid) && (
              <RelatedLinks
                key={sid + (nid || eid)}
                sid={sid}
                nodeId={nid}
                evidenceId={nid ? "" : eid}
                navigate={navigate}
                openEvidence={openEvidence}
              />
            )}
          </div>
          <div className="drawer-bottom">
            <Link2 size={13} />
            <span>{t("所有证据绑定当前快照")}</span>
            <button
              className="icon-button"
              aria-label={t("复制当前链接")}
              onClick={() => void copy(window.location.href)}
            >
              <Copy size={14} />
            </button>
          </div>
        </>
      )}
    </aside>
  );
}

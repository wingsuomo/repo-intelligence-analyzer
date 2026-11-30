"use client";

import { useI18n } from "./locale-provider";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { BookOpen, FileCode2, Network, Route } from "lucide-react";
import { api, type GraphNode, type RelatedResources } from "@/lib/api";

export function nodeLocation(node: GraphNode): Record<string, string> {
  const system = node.kind === "component" || node.kind === "module";
  return {
    page: "explore",
    view: system ? "system" : "code",
    level: system ? "1" : node.kind === "file" ? "2" : "3",
    focus: system ? "" : node.id,
    node: node.id,
    evidence: "",
    cursor: "",
  };
}

export default function RelatedLinks({
  sid,
  nodeId = "",
  evidenceId = "",
  slug = "",
  navigate,
  openEvidence,
}: {
  sid: string;
  nodeId?: string;
  evidenceId?: string;
  slug?: string;
  navigate: (changes: Record<string, string>) => void;
  openEvidence: (id: string) => void;
}) {
  const { t } = useI18n();
  const [cursor, setCursor] = useState(0);
  const selection = new URLSearchParams(
    nodeId
      ? { node_id: nodeId }
      : evidenceId
        ? { evidence_id: evidenceId }
        : { slug },
  );
  selection.set("cursor", String(cursor));
  selection.set("limit", "12");
  const related = useQuery({
    queryKey: ["related", sid, nodeId, evidenceId, slug, cursor],
    queryFn: () =>
      api<RelatedResources>(`/snapshots/${sid}/related?${selection}`),
    enabled: !!(nodeId || evidenceId || slug),
  });
  if (related.isPending)
    return <p className="muted">{t("正在查找引用关联…")}</p>;
  if (related.isError)
    return (
      <button className="text-button" onClick={() => void related.refetch()}>
        {t("重新加载源码与章节关联")}
      </button>
    );
  return (
    <section className="related-resources" aria-label={t("源码与 Wiki 关联")}>
      <h4>
        <BookOpen size={15} />{" "}
        {slug ? t("章节对应的实现") : t("引用此处的 Wiki")}
      </h4>
      {!slug &&
        (!related.data.pages.length ? (
          <p className="muted">{t("当前 Wiki 尚未引用这一源码范围。")}</p>
        ) : (
          <div className="related-pages">
            {related.data.pages.map((page) => (
              <button
                className="relation-row"
                key={page.slug}
                onClick={() =>
                  navigate({
                    page: "wiki",
                    slug: page.slug,
                    kind: "",
                    evidence: "",
                    node: "",
                  })
                }
              >
                <BookOpen size={15} />
                <span>
                  {page.title}
                  <small>{t(page.reason)}</small>
                </span>
              </button>
            ))}
          </div>
        ))}
      {(slug || evidenceId) && (
        <>
          <p className="muted">
            {t("按引用范围关联 · ")}
            {related.data.total_nodes} {t(" 个实体")}
          </p>
          <div className="related-nodes">
            {related.data.nodes.map((node) => (
              <div className="related-node" key={node.id}>
                <strong>{node.name}</strong>
                <small>
                  {node.kind} · {node.file_path}
                </small>
                <div className="related-actions">
                  <button onClick={() => navigate(nodeLocation(node))}>
                    <Network size={13} />
                    {t("图中查看")}
                  </button>
                  <button onClick={() => openEvidence(node.evidence_ids[0])}>
                    <FileCode2 size={13} />
                    {t("源码")}
                  </button>
                  {node.kind === "function" && (
                    <button
                      onClick={() =>
                        navigate({
                          page: "flows",
                          entry: node.id,
                          flow: "",
                          node: node.id,
                          evidence: "",
                          component: "",
                        })
                      }
                    >
                      <Route size={13} />
                      {t("从此追踪")}
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
          {(cursor > 0 || related.data.next_cursor != null) && (
            <div className="compact-pagination">
              <button
                disabled={!cursor}
                onClick={() => setCursor(Math.max(0, cursor - 12))}
              >
                {t("上一页")}
              </button>
              <span>{Math.floor(cursor / 12) + 1}</span>
              <button
                disabled={related.data.next_cursor == null}
                onClick={() => setCursor(related.data.next_cursor!)}
              >
                {t("下一页")}
              </button>
            </div>
          )}
        </>
      )}
    </section>
  );
}

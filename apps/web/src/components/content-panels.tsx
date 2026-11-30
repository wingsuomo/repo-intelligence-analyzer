"use client";

import { useI18n } from "./locale-provider";
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import ReactMarkdown, { defaultUrlTransform } from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  ArrowUpRight,
  BookOpen,
  Box,
  Check,
  CheckCircle2,
  ChevronRight,
  Clock,
  Code2,
  FileCode2,
  Folder,
  GitBranch,
  GitCompareArrows,
  Layers,
  LoaderCircle,
  MessageSquare,
  Play,
  Plus,
  RefreshCw,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
  Terminal,
  TriangleAlert,
  X,
} from "lucide-react";
import {
  api,
  post,
  terminal,
  stageNames,
  snapshotLabel,
  type Repo,
  type Overview,
  type GraphNode,
  type Flow,
  type WikiPage,
  type Job,
  type Snapshot,
  type Answer,
  type QuestionModels,
} from "@/lib/api";
import { EmptyState, ErrorState, StatusBadge } from "./evidence-drawer";
import FlowExplorer from "./flow-explorer";
import AnalysisModelPicker, { useAnalysisModel } from "./analysis-model-picker";
import RelatedLinks from "./related-links";
import { resolveWikiSlug, wikiTopic } from "@/lib/wiki-navigation";

export type Navigate = (changes: Record<string, string>) => void;
export type PanelProps = {
  repo: Repo;
  sid: string;
  overview?: Overview;
  navigate: Navigate;
  openEvidence: (id: string) => void;
  notify: (message: string) => void;
};

export function Workspace({
  repos,
  navigate,
  onImport,
}: {
  repos: Repo[];
  navigate: Navigate;
  onImport: () => void;
}) {
  const { t, locale } = useI18n();
  return (
    <div className="scroll-page workspace-page">
      <div className="page-intro">
        <span className="eyebrow">YOUR KNOWLEDGE WORKSPACE</span>
        <h1>{t("把代码，读成一张地图。")}</h1>
        <p>{t("从架构全景到一行实现，沿着真实证据探索你的仓库。")}</p>
      </div>
      <div className="section-title">
        <h3>
          {t("我的仓库 ")}
          <span>{repos.length}</span>
        </h3>
        <button className="button primary" onClick={onImport}>
          <Plus size={16} />
          {t("导入仓库")}
        </button>
      </div>
      <div className="repo-cards">
        {repos.map((repo, i) => (
          <button
            className="repo-card"
            key={repo.id}
            onClick={() =>
              navigate({
                repo: repo.id,
                snapshot: "",
                node: "",
                page: "explore",
                focus: "",
                level: "1",
              })
            }
          >
            <div className="repo-card-heading">
              <div className={`repo-avatar color-${i % 3}`}>
                <GitBranch size={24} />
              </div>
              <ArrowUpRight size={19} />
            </div>
            <h2>{repo.name}</h2>
            <p>{repo.purpose}</p>
            <div className="language-tags">
              {Object.keys(repo.languages)
                .slice(0, 3)
                .map((l) => (
                  <span key={l}>{l}</span>
                ))}
            </div>
            <div className="repo-card-footer">
              <span>
                <CheckCircle2 size={13} />
                {repo.commit_sha ? t("快照已发布") : t("正在分析")}
              </span>
              <code>{repo.commit_sha?.slice(0, 8) || "—"}</code>
            </div>
          </button>
        ))}
        <button className="repo-card add-repo" onClick={onImport}>
          <Plus size={26} />
          <h3>{t("探索另一个仓库")}</h3>
          <p>{t("Git 地址或本地项目目录")}</p>
        </button>
      </div>
      <div className="workspace-note">
        <ShieldCheck size={20} />
        <div>
          <h4>{t("基于源码，有据可循")}</h4>
          <p>
            {t(
              "分析固定到 Commit。事实与推断独立标记，所有代码引用都能回到原始位置。",
            )}
          </p>
        </div>
      </div>
    </div>
  );
}

export function OverviewPanel({
  repo,
  sid,
  overview,
  navigate,
  openEvidence,
}: PanelProps) {
  const { t, locale } = useI18n();
  if (!overview) return <div className="skeleton-page" />;
  return (
    <div className="scroll-page overview-page">
      <div className="overview-hero">
        <div className="eyebrow">
          <GitBranch size={14} /> REPOSITORY OVERVIEW
        </div>
        <h1>{repo.name}</h1>
        <p>{overview.purpose}</p>
        <div className="hero-actions">
          <button
            className="button primary"
            onClick={() => navigate({ page: "explore", level: "1" })}
          >
            <Layers size={16} />
            {t("探索系统架构")}
          </button>
          <button
            className="button"
            onClick={() => navigate(wikiTopic("overview"))}
          >
            <BookOpen size={16} />
            {t("阅读项目 Wiki")}
          </button>
        </div>
      </div>
      <div className="metrics-row">
        {[
          [overview.coverage.indexed_files, t("已索引文件")],
          [overview.node_count, t("结构节点")],
          [overview.edge_count, t("结构关系")],
          [overview.evidence_count, t("源码证据")],
        ].map(([number, label]) => (
          <div key={label}>
            <strong>{Number(number).toLocaleString(locale)}</strong>
            <span>{label}</span>
          </div>
        ))}
      </div>
      {!!overview.explanations?.length && (
        <section className="explanation-panel">
          <div className="section-title">
            <h3>{t("系统如何工作")}</h3>
            <span className="badge uncertain">
              {t("模型解释 · 源码可核对")}
            </span>
          </div>
          <div className="explanation-grid">
            {overview.explanations
              .filter((e) => e.kind !== "overview")
              .map((explanation) => (
                <article className="explanation-card" key={explanation.id}>
                  <h4>{explanation.title}</h4>
                  {explanation.claims.slice(0, 2).map((claim, index) => (
                    <div key={index}>
                      <p>{claim.text}</p>
                      <button
                        className="text-button"
                        onClick={() => openEvidence(claim.evidence_ids[0])}
                      >
                        <FileCode2 size={14} />
                        {t("核对源码")}
                      </button>
                    </div>
                  ))}
                </article>
              ))}
          </div>
        </section>
      )}
      {overview.incremental && (
        <p className="muted">
          {t(
            "本次复用 {files} 个文件的解析、{vectors} 个向量、{chapters} 个章节；重新解析 {parsed} 个文件。",
            {
              files: overview.incremental.reused_files.toLocaleString(locale),
              vectors: (
                overview.retrieval?.reused_embeddings || 0
              ).toLocaleString(locale),
              chapters:
                overview.incremental.reused_chapters.length.toLocaleString(
                  locale,
                ),
              parsed:
                overview.incremental.recomputed_files.toLocaleString(locale),
            },
          )}
        </p>
      )}
      <div className="section-title">
        <h3>{t("从核心模块开始")}</h3>
        <button
          className="text-button"
          onClick={() => navigate({ page: "explore" })}
        >
          {t("全部模块 ")}
          <ChevronRight size={14} />
        </button>
      </div>
      <div className="module-grid">
        {overview.modules.slice(0, 6).map((n) => (
          <button
            key={n.id}
            className="module-card"
            onClick={() =>
              navigate({ page: "explore", node: n.id, focus: n.id, level: "2" })
            }
          >
            <span className="module-icon">
              <Box size={19} />
            </span>
            <div>
              <h4>{n.name}</h4>
              <p>
                {n.file_count} {t(" 个文件 · ")}
                {n.symbol_count} {t(" 个符号")}
              </p>
            </div>
            <ChevronRight size={16} />
          </button>
        ))}
      </div>
      <div className="overview-bottom">
        <section>
          <h3>{t("语言与解析范围")}</h3>
          {Object.entries(overview.languages)
            .sort((a, b) => b[1] - a[1])
            .slice(0, 6)
            .map(([language, count], i) => (
              <div className="language-row" key={language}>
                <span>
                  <i className={`color-dot color-${i % 3}`} />
                  {language}
                </span>
                <div>
                  <i
                    style={{
                      width: `${Math.max(3, (count / overview.coverage.indexed_files) * 100)}%`,
                    }}
                  />
                </div>
                <small>
                  {count} {t(" 文件")}
                </small>
              </div>
            ))}
        </section>
        <section className="coverage-panel">
          <h3>
            <ShieldCheck size={17} />
            {t("快照质量")}
          </h3>
          <p>
            {t("源码定位已校验，所有引用绑定")}{" "}
            <code>{overview.commit_sha.slice(0, 8)}</code>。
          </p>
          <div>
            {overview.coverage.parsed_files} /{" "}
            {overview.coverage.supported_files} {t(" 个支持语言文件已解析")}
          </div>
          <p>
            {overview.coverage.parse_errors.length} {t(" 个解析错误 ·")}{" "}
            {overview.coverage.skipped_files} {t(" 个未索引文件")}
          </p>
          {!!overview.coverage.fallback_files?.length && (
            <p>
              {overview.coverage.fallback_files.length}{" "}
              {t(" 个文件由 TypeScript 编译器补充解析，保留原始源码与行号。")}
            </p>
          )}
          {overview.warnings.map((w) => (
            <p className="notice" key={w}>
              <TriangleAlert size={14} />
              {w}
            </p>
          ))}
          <small>
            {t("解析器：")}
            {overview.parser_version}
            <br />
            {t("尚未采集运行时 Trace；调用候选保留为推断。")}
          </small>
        </section>
      </div>
    </div>
  );
}

export const FlowPanel = FlowExplorer;

export function WikiPanel({
  sid,
  slug,
  openEvidence,
  navigate,
}: PanelProps & { slug: string }) {
  const { t, locale } = useI18n();
  const requestedKind = useSearchParams().get("kind") || "";
  const catalog = useQuery({
    queryKey: ["catalog", sid],
    queryFn: () =>
      api<{ slug: string; title: string; kind: string }[]>(
        `/snapshots/${sid}/wiki/catalog`,
      ),
  });
  const selectedSlug = resolveWikiSlug(catalog.data || [], slug, requestedKind);
  const page = useQuery({
    queryKey: ["wiki", sid, selectedSlug],
    queryFn: () =>
      api<WikiPage>(`/snapshots/${sid}/wiki/pages/${selectedSlug}`),
    enabled: !!selectedSlug,
  });
  return (
    <div className="wiki-page">
      <aside className="wiki-toc">
        <span className="section-label">{t("仓库知识库")}</span>
        {catalog.data?.map((p, i) => (
          <button
            className={p.slug === selectedSlug ? "active" : ""}
            onClick={() => navigate({ slug: p.slug, kind: "" })}
            key={p.slug}
          >
            <BookOpen size={16} />
            {p.title}
          </button>
        ))}
        <div className="toc-note">
          <ShieldCheck size={17} />
          <p>
            {t("源码知识库")}
            <br />
            <span>{t("由当前快照生成")}</span>
          </p>
        </div>
      </aside>
      <div className="wiki-reading scroll-page">
        <div className="article-meta">
          <span className="eyebrow">REPOSITORY KNOWLEDGE</span>
          <span className="badge neutral">
            {page.data?.mode === "model_generated"
              ? t("模型生成 · 引用已校验")
              : t("结构摘要")}
          </span>
        </div>
        {catalog.isError ? (
          <ErrorState
            error={catalog.error}
            retry={() => void catalog.refetch()}
          />
        ) : catalog.isLoading || page.isLoading ? (
          <div className="skeleton-page" />
        ) : page.isError ? (
          <ErrorState error={page.error} />
        ) : !selectedSlug ? (
          <EmptyState
            title={t("没有匹配的章节")}
            description={t("当前快照没有此章节，请从左侧目录选择。")}
          />
        ) : (
          <article className="markdown">
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              urlTransform={(url) =>
                url.startsWith("evidence:") ? url : defaultUrlTransform(url)
              }
              components={{
                a: ({ href, children }) =>
                  href?.startsWith("evidence:") ? (
                    <button
                      className="citation-link"
                      onClick={() => openEvidence(href.slice(9))}
                    >
                      <FileCode2 size={13} />
                      {children}
                    </button>
                  ) : (
                    <a href={href} target="_blank" rel="noreferrer">
                      {children}
                    </a>
                  ),
              }}
            >
              {page.data?.markdown || ""}
            </ReactMarkdown>
          </article>
        )}
        {selectedSlug && (
          <RelatedLinks
            key={sid + selectedSlug}
            sid={sid}
            slug={selectedSlug}
            navigate={navigate}
            openEvidence={openEvidence}
          />
        )}
        <div className="article-footer">
          <ShieldCheck size={15} />
          {t("此章节与当前快照绑定 ·")}{" "}
          {page.data?.mode === "model_generated"
            ? t("解释属于推断，点击引用核对源码")
            : t("结构模式")}
        </div>
      </div>
    </div>
  );
}

export function AskPanel({ sid, repo, overview, openEvidence }: PanelProps) {
  const { t, locale } = useI18n();
  const requestVersion = useRef(0);
  const models = useQuery({
    queryKey: ["question-models"],
    queryFn: () => api<QuestionModels>("/models"),
    staleTime: 60_000,
  });
  const [selectedModel, setSelectedModel] = useState("");
  const activeModel = models.data?.models.some((m) => m.id === selectedModel)
    ? selectedModel
    : models.data?.default_model || "";
  useEffect(() => {
    if (!models.data) return;
    try {
      setSelectedModel(
        localStorage.getItem(`repo-question-model:${models.data.provider}`) ||
          "",
      );
    } catch {
      /* The configured default also works without browser storage. */
    }
  }, [models.data]);
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState<
    { question: string; model: string; answer?: Answer; error?: string }[]
  >([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    requestVersion.current += 1;
    setMessages([]);
    setBusy(false);
  }, [sid]);
  async function ask(text: string) {
    if (!text.trim() || busy || !models.data) return;
    const version = ++requestVersion.current;
    setInput("");
    setBusy(true);
    setMessages((m) => [...m, { question: text, model: activeModel }]);
    try {
      const answer = await post<Answer>(`/snapshots/${sid}/questions`, {
        question: text,
        model: activeModel || undefined,
      });
      if (version !== requestVersion.current) return;
      setMessages((m) =>
        m.map((v, i) => (i === m.length - 1 ? { ...v, answer } : v)),
      );
    } catch (e) {
      if (version !== requestVersion.current) return;
      setMessages((m) =>
        m.map((v, i) =>
          i === m.length - 1 ? { ...v, error: (e as Error).message } : v,
        ),
      );
    } finally {
      if (version === requestVersion.current) setBusy(false);
    }
  }
  return (
    <div className="ask-page">
      <div className="ask-scroll scroll-page">
        {!messages.length ? (
          <div className="ask-welcome">
            <div className="ask-mark">
              <Sparkles size={30} />
            </div>
            <div className="eyebrow">ASK YOUR REPOSITORY</div>
            <h1>{t("让每个问题，都有代码作答。")}</h1>
            <p>
              {t("从 {repo} 的真实源码中查找实现入口。", { repo: repo.name })}
            </p>
            <div className="suggestion-grid">
              {[
                t("检索流程在哪里实现？"),
                t("Wiki 文档是如何生成的？"),
                t("源码引用如何定位？"),
                t("从哪个入口开始阅读？"),
              ].map((q) => (
                <button
                  disabled={busy || !models.data}
                  onClick={() => void ask(q)}
                  key={q}
                >
                  <MessageSquare size={17} />
                  {q}
                  <ArrowUpRight size={14} />
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((m, i) => (
            <div className="conversation-turn" key={i}>
              <div className="user-question">
                <span>{t("你")}</span>
                <p>{m.question}</p>
              </div>
              <div className="assistant-answer">
                <span className="answer-avatar">
                  <Sparkles size={17} />
                </span>
                <div>
                  <p className="answer-model">
                    {m.answer
                      ? m.answer.model?.id.replace(/^codex:/, "") ||
                        t("源码检索")
                      : m.model.replace(/^codex:/, "") || t("源码检索")}
                  </p>
                  {m.error ? (
                    <p className="notice">{m.error}</p>
                  ) : m.answer ? (
                    <>
                      {m.answer.mode === "model_grounded" &&
                      m.answer.claims.length ? (
                        <div className="grounded-answer">
                          <span className="badge uncertain">
                            {t("模型解释 · 引用已定位")}
                          </span>
                          {m.answer.claims.map((claim, index) => (
                            <section key={index}>
                              <ReactMarkdown remarkPlugins={[remarkGfm]}>
                                {claim.text}
                              </ReactMarkdown>
                              <div className="claim-links">
                                {claim.evidence_ids.map((eid, number) => (
                                  <button
                                    className="citation-link"
                                    key={eid}
                                    onClick={() => openEvidence(eid)}
                                  >
                                    <FileCode2 size={13} />
                                    {t("源码 ")}
                                    {number + 1}
                                  </button>
                                ))}
                              </div>
                            </section>
                          ))}
                        </div>
                      ) : (
                        <p>{m.answer.answer}</p>
                      )}
                      {m.answer.mode !== "model_grounded" && (
                        <div className="answer-citations">
                          {m.answer.claims.map((c, claimIndex) => (
                            <button
                              key={c.node_id || claimIndex}
                              onClick={() => openEvidence(c.evidence_ids[0])}
                            >
                              <FileCode2 size={17} />
                              <span>
                                {c.text}
                                <small>
                                  {c.status === "inferred"
                                    ? t("模型解释 · ")
                                    : ""}
                                  {t("源码已定位 · 点击核对原始实现")}
                                </small>
                              </span>
                              <ChevronRight size={15} />
                            </button>
                          ))}
                        </div>
                      )}
                      <p className="answer-warning">{m.answer.warnings[0]}</p>
                    </>
                  ) : (
                    <p className="inline-loading">
                      <LoaderCircle size={15} />
                      {t("正在检索当前快照并整理有依据的回答…")}
                    </p>
                  )}
                </div>
              </div>
            </div>
          ))
        )}
      </div>
      <form
        className="ask-composer"
        onSubmit={(e) => {
          e.preventDefault();
          void ask(input);
        }}
      >
        <section className="question-model-control">
          <label htmlFor="question-model">
            <Sparkles size={15} />
            {t("问答模型")}
          </label>
          <select
            id="question-model"
            value={activeModel}
            disabled={busy || !models.data?.models.length}
            onChange={(e) => {
              setSelectedModel(e.target.value);
              try {
                localStorage.setItem(
                  `repo-question-model:${models.data?.provider}`,
                  e.target.value,
                );
              } catch {}
            }}
          >
            {!models.data?.models.length && (
              <option value="">
                {models.isPending
                  ? t("加载模型…")
                  : models.error
                    ? t("模型列表加载失败")
                    : t("源码检索（未配置模型）")}
              </option>
            )}
            {models.data?.models.map((model) => (
              <option key={model.id} value={model.id}>
                {model.label}
                {model.id === models.data.default_model ? t(" · 默认") : ""}
              </option>
            ))}
          </select>
          <span>
            {models.data?.provider === "codex-cli"
              ? "Codex CLI"
              : models.data?.provider === "openai"
                ? t("OpenAI 兼容服务")
                : ""}
          </span>
          <button
            type="button"
            className="model-refresh"
            aria-label={t("刷新模型列表")}
            disabled={busy || models.isFetching}
            onClick={() => void models.refetch()}
          >
            <RefreshCw size={14} />
          </button>
        </section>
        {models.error && (
          <p className="form-error" role="alert">
            {models.error.message}
            {t("，请刷新模型列表。")}
          </p>
        )}
        <div>
          <textarea
            aria-label={t("仓库问题")}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={t("询问实现、搜索符号或文件路径…")}
            rows={2}
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                !e.shiftKey &&
                !e.nativeEvent.isComposing
              ) {
                e.preventDefault();
                void ask(input);
              }
            }}
          />
          <button
            className="send-button"
            aria-label={t("发送问题")}
            disabled={busy || !input.trim() || !models.data}
          >
            <Send size={17} />
          </button>
        </div>
        <p>
          <ShieldCheck size={12} />
          {models.data?.provider && models.data.provider !== "none"
            ? t("混合检索与模型回答 · 引用绑定当前快照")
            : t("源码检索 · 当前快照为结构模式")}{" "}
          {t("· Enter 发送")}
        </p>
      </form>
    </div>
  );
}

export function JobsPanel({ repo, sid, navigate, notify }: PanelProps) {
  const { t, locale } = useI18n();
  const analysis = useAnalysisModel();
  const [submitting, setSubmitting] = useState(false);
  const qc = useQueryClient();
  const jobs = useQuery({
    queryKey: ["jobs", repo.id],
    queryFn: () => api<Job[]>(`/jobs?repo_id=${repo.id}`),
    refetchInterval: 2000,
  });
  const [selected, setSelected] = useState("");
  const jid = selected || jobs.data?.[0]?.id || "";
  const detail = useQuery({
    queryKey: ["job", jid],
    queryFn: () => api<Job>(`/jobs/${jid}`),
    enabled: !!jid,
    refetchInterval: (q) =>
      q.state.data && terminal.has(q.state.data.status) ? false : 2000,
  });
  useEffect(() => {
    if (!jid || !detail.data || terminal.has(detail.data.status)) return;
    const stream = new EventSource(`/api/v1/jobs/${jid}/events`);
    const refresh = () => {
      void qc.invalidateQueries({ queryKey: ["job", jid] });
      void qc.invalidateQueries({ queryKey: ["repos"] });
    };
    [
      "stage.started",
      "stage.progress",
      "snapshot.published",
      "job.completed",
      "job.partial",
      "job.cancelled",
      "stage.failed",
    ].forEach((name) => stream.addEventListener(name, refresh));
    return () => stream.close();
  }, [jid, detail.data?.status, qc]);
  const job = detail.data;
  async function action(kind: string) {
    try {
      const value = await post<Job>(`/jobs/${jid}/${kind}`);
      setSelected(value.id);
      qc.setQueryData(["job", value.id], value);
      void qc.invalidateQueries({ queryKey: ["job", value.id] });
      void qc.invalidateQueries({ queryKey: ["jobs"] });
      notify(kind === "cancel" ? t("已请求取消") : t("已创建重试任务"));
    } catch (e) {
      notify((e as Error).message);
    }
  }
  return (
    <div className="jobs-page scroll-page">
      <div className="section-title">
        <div>
          <div className="eyebrow">ANALYSIS PIPELINE</div>
          <h1>{t("每一步，都有迹可循。")}</h1>
          <p className="muted">
            {t("持久化任务状态与实时事件，浏览器关闭不会取消后台分析。")}
          </p>
        </div>
        <div className="analysis-launch-controls">
          <AnalysisModelPicker
            selection={analysis}
            disabled={submitting}
            label={t("新分析模型")}
          />
          <button
            className="button"
            disabled={submitting || !analysis.ready}
            onClick={async () => {
              setSubmitting(true);
              try {
                const j = await post<Job>(`/repos/${repo.id}/analyses`, {
                  ref: "HEAD",
                  model: analysis.model || undefined,
                });
                setSelected(j.id);
                void jobs.refetch();
              } catch (e) {
                notify((e as Error).message);
              } finally {
                setSubmitting(false);
              }
            }}
          >
            <RefreshCw size={15} />
            {t("重新分析")}
          </button>
        </div>
      </div>
      {!job ? (
        <EmptyState
          title={t("暂无分析任务")}
          description={t("导入仓库或发起分析后，进度会显示在这里。")}
        />
      ) : (
        <>
          <div className="job-selection">
            <select
              aria-label={t("选择分析任务")}
              value={jid}
              onChange={(e) => setSelected(e.target.value)}
            >
              {jobs.data?.map((j) => (
                <option key={j.id} value={j.id}>
                  {t(stageNames[j.status] || j.status)} ·{" "}
                  {new Date(j.created_at).toLocaleString(locale)} ·{" "}
                  {j.id.slice(-6)}
                  {j.model?.provider !== "none" && j.model?.id
                    ? ` · ${j.model.id.replace(/^codex:/, "")}`
                    : ""}
                </option>
              ))}
            </select>
            <span
              className={`badge ${job.status === "FAILED" ? "uncertain" : "verified"}`}
            >
              {!terminal.has(job.status) && <LoaderCircle size={13} />}{" "}
              {t(stageNames[job.status] || job.status)}
            </span>
            {terminal.has(job.status) ? (
              <button
                className="button subtle"
                onClick={() => void action("retry")}
              >
                {t("重试分析")}
              </button>
            ) : (
              <button
                className="button subtle"
                onClick={() => void action("cancel")}
                disabled={job.status === "CANCEL_REQUESTED"}
              >
                {t("取消任务")}
              </button>
            )}
          </div>
          <p className="job-model">
            {t("本次分析模型：")}
            <strong>
              {job.model
                ? job.model.provider === "none"
                  ? t("仅结构分析")
                  : job.model.id.replace(/^codex:/, "")
                : t("旧任务未记录模型")}
            </strong>
            {job.model && t(" · 重试沿用此模型")}
          </p>
          <div className="pipeline-stages">
            {[
              "FETCHING",
              "SCANNING",
              "PARSING",
              "INDEXING",
              "ANALYZING",
              "ARCHITECTURE",
              "CATALOG",
              "DOCUMENTING",
              "FLOWING",
              "VALIDATING",
              "PUBLISHING",
            ].map((stage, index) => {
              const current = [
                "FETCHING",
                "SCANNING",
                "PARSING",
                "INDEXING",
                "ANALYZING",
                "ARCHITECTURE",
                "CATALOG",
                "DOCUMENTING",
                "FLOWING",
                "VALIDATING",
                "PUBLISHING",
                "COMPLETED",
              ].indexOf(job.stage);
              const complete = current > index;
              return (
                <div
                  className={
                    complete ? "complete" : stage === job.stage ? "current" : ""
                  }
                  key={stage}
                >
                  <span>
                    {complete ? (
                      <Check size={15} />
                    ) : stage === job.stage && !terminal.has(job.status) ? (
                      <LoaderCircle size={15} />
                    ) : (
                      index + 1
                    )}
                  </span>
                  <div>
                    <strong>{t(stageNames[stage] || stage)}</strong>
                    <small>
                      {complete
                        ? t("已完成")
                        : stage === job.stage
                          ? job.total
                            ? `${job.done} / ${job.total}`
                            : t(stageNames[job.status] || job.status)
                          : t("等待执行")}
                    </small>
                  </div>
                </div>
              );
            })}
          </div>
          {job.error && <p className="notice">{job.error}</p>}
          {job.warnings?.map((w) => (
            <p className="notice" key={w}>
              {w}
            </p>
          ))}
          {job.snapshot_id && (
            <button
              className="button primary"
              onClick={() =>
                navigate({
                  snapshot: job.snapshot_id!,
                  page: "explore",
                  node: "",
                  focus: "",
                  level: "1",
                })
              }
            >
              <Layers size={15} />
              {t("打开已发布快照")}
            </button>
          )}
          <div className="job-log">
            <h4>
              <Terminal size={15} />
              {t("事件日志 ")}
              <span>{t("持久化 · 可恢复订阅")}</span>
            </h4>
            {job.events?.slice(-20).map((e) => (
              <div key={e.seq}>
                <code>{String(e.seq).padStart(3, "0")}</code>
                <span>{e.event}</span>
                <strong>{t(stageNames[e.stage] || e.stage || "—")}</strong>
                {e.total ? (
                  <small>
                    {e.done} / {e.total}
                  </small>
                ) : null}
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}

export function ComparePanel({ repo, sid, navigate, notify }: PanelProps) {
  const { t, locale } = useI18n();
  const analysis = useAnalysisModel();
  const [submitting, setSubmitting] = useState(false);
  const snapshots = useQuery({
    queryKey: ["snapshots", repo.id],
    queryFn: () => api<Snapshot[]>(`/repos/${repo.id}/snapshots`),
  });
  const refs = useQuery({
    queryKey: ["refs", repo.id],
    queryFn: () =>
      api<{ sha: string; message: string }[]>(`/repos/${repo.id}/refs`),
  });
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const fromId = from || snapshots.data?.[1]?.id || "";
  const toId = to || sid;
  const comparison = useQuery({
    queryKey: ["compare", repo.id, fromId, toId],
    queryFn: () =>
      api<{
        summary: Record<string, number>;
        changes: { path: string; change: string }[];
        comparison_compatibility: string;
        compatibility_reasons: string[];
        same_commit: boolean;
        analysis_changes: {
          parser_from: string;
          parser_to: string;
          indexed_added: string[];
          indexed_removed: string[];
          detected_symbols_added: number;
          detected_symbols_removed: number;
        };
        symbols?: {
          stable: number | null;
          added: GraphNode[];
          removed: GraphNode[];
          modified: unknown[];
        };
        impact?: {
          affected_files: string[];
          changes: { path: string; level: string }[];
        };
        warnings: string[];
      }>(`/repos/${repo.id}/compare?from=${fromId}&to=${toId}`),
    enabled: !!fromId && !!toId,
  });
  async function previous() {
    const ref = refs.data?.[1];
    if (!ref || submitting || !analysis.ready) return;
    setSubmitting(true);
    try {
      await post(`/repos/${repo.id}/analyses`, {
        ref: ref.sha,
        model: analysis.model || undefined,
      });
      navigate({ page: "jobs" });
      notify(t("正在分析上一个 Commit"));
    } catch (e) {
      notify((e as Error).message);
    } finally {
      setSubmitting(false);
    }
  }
  return (
    <div className="scroll-page compare-page">
      <div className="eyebrow">COMMIT COMPARISON</div>
      <h1>{t("看清变化，理解影响。")}</h1>
      <p className="muted">
        {t("选择两个已发布快照，比较源码、符号身份与依赖影响。")}
      </p>
      {(snapshots.data?.length || 0) < 2 ? (
        <div className="compare-empty">
          <GitCompareArrows size={42} />
          <h2>{t("准备第二个快照")}</h2>
          <p>
            {t("当前已有一个不可变快照。分析历史 Commit 后，便可以对照阅读。")}
          </p>
          {refs.data?.[1] ? (
            <div className="analysis-history-controls">
              <AnalysisModelPicker selection={analysis} disabled={submitting} />
              <button
                className="button primary"
                disabled={submitting || !analysis.ready}
                onClick={() => void previous()}
              >
                <GitBranch size={16} />
                {t("分析上一个 Commit · ")}
                {refs.data[1].sha.slice(0, 8)}
              </button>
            </div>
          ) : (
            <p className="notice">
              {t("此仓库暂时没有可用历史 Commit。提交代码后可重新分析。")}
            </p>
          )}
        </div>
      ) : (
        <>
          <div className="compare-selects">
            <label>
              {t("基线版本")}
              <select value={fromId} onChange={(e) => setFrom(e.target.value)}>
                {snapshots.data?.map((s) => (
                  <option key={s.id} value={s.id}>
                    {snapshotLabel(s, locale)}
                  </option>
                ))}
              </select>
            </label>
            <GitCompareArrows size={24} />
            <label>
              {t("对比版本")}
              <select value={toId} onChange={(e) => setTo(e.target.value)}>
                {snapshots.data?.map((s) => (
                  <option key={s.id} value={s.id}>
                    {snapshotLabel(s, locale)}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {comparison.isError ? (
            <ErrorState error={comparison.error} />
          ) : (
            <>
              <div className="diff-summary">
                {Object.entries(comparison.data?.summary || {}).map(
                  ([key, value]) => (
                    <span className={key} key={key}>
                      {key === "added" ? "+" : key === "removed" ? "−" : "~"}{" "}
                      {value}{" "}
                      {key === "added"
                        ? t("新增")
                        : key === "removed"
                          ? t("删除")
                          : t("修改")}
                    </span>
                  ),
                )}
              </div>
              {comparison.data?.symbols &&
                comparison.data.comparison_compatibility ===
                  "symbol_identity" && (
                  <p className="muted">
                    {t("稳定符号 ")}
                    {comparison.data.symbols.stable} {t(" 个 · 新增符号")}{" "}
                    {comparison.data.symbols.added.length} {t(" 个 · 移除符号")}{" "}
                    {comparison.data.symbols.removed.length}{" "}
                    {t(" 个 · 修改函数体")}{" "}
                    {comparison.data.symbols.modified.length} {t(" 个")}
                  </p>
                )}
              {!!comparison.data?.compatibility_reasons.length && (
                <section className="analysis-diff notice">
                  <h3>{t("分析能力变化 · 已降级为文件比较")}</h3>
                  <p>
                    {comparison.data.same_commit
                      ? t("两个快照属于同一 Commit。")
                      : t("代码变化按 Git 对象比较。")}{" "}
                    {t("以下变化来自解析或覆盖范围，不计为代码新增或删除。")}
                  </p>
                  <p>
                    {t("解析器：")}
                    {comparison.data.analysis_changes.parser_from} →{" "}
                    {comparison.data.analysis_changes.parser_to}
                  </p>
                  <p>
                    {t("新纳入索引")}{" "}
                    {comparison.data.analysis_changes.indexed_added.length}{" "}
                    {t("个文件，退出索引")}{" "}
                    {comparison.data.analysis_changes.indexed_removed.length}{" "}
                    {t("个文件； 新检测到")}{" "}
                    {comparison.data.analysis_changes.detected_symbols_added}{" "}
                    {t("个符号，少检测到")}{" "}
                    {comparison.data.analysis_changes.detected_symbols_removed}{" "}
                    {t("个符号。")}
                  </p>
                  {!!comparison.data.analysis_changes.indexed_added.length && (
                    <details>
                      <summary>{t("新纳入索引的文件")}</summary>
                      <ul>
                        {comparison.data.analysis_changes.indexed_added.map(
                          (p) => (
                            <li key={p}>{p}</li>
                          ),
                        )}
                      </ul>
                    </details>
                  )}
                </section>
              )}
              {!!comparison.data?.impact?.affected_files.length && (
                <details className="impact-details">
                  <summary>
                    {t("静态依赖影响 ·")}{" "}
                    {comparison.data.impact.affected_files.length}{" "}
                    {t(" 个文件")}
                  </summary>
                  <ul>
                    {comparison.data.impact.affected_files.map((path) => (
                      <li key={path}>
                        <code>{path}</code>
                      </li>
                    ))}
                  </ul>
                </details>
              )}
              <div className="diff-files">
                {comparison.data?.changes.map((f) => (
                  <div key={f.path}>
                    <FileCode2 size={16} />
                    <code>{f.path}</code>
                    <span className={`diff-badge ${f.change}`}>{f.change}</span>
                  </div>
                ))}
              </div>
              {comparison.data && !comparison.data.changes.length && (
                <EmptyState
                  title={t("文件内容一致")}
                  description={
                    comparison.data.same_commit
                      ? t("两个快照固定到同一 Commit，没有代码变更。")
                      : t("本次比较范围内的文件没有内容变化。")
                  }
                />
              )}
              {comparison.data?.warnings.map((w) => (
                <p className="notice" key={w}>
                  {w}
                </p>
              ))}
            </>
          )}
        </>
      )}
    </div>
  );
}

export function SettingsPanel({ repo, overview }: PanelProps) {
  const { t, locale } = useI18n();
  return (
    <div className="scroll-page settings-page">
      <div className="eyebrow">REPOSITORY SETTINGS</div>
      <h1>{t("分析配置")}</h1>
      <p className="muted">{t("当前本地首版的实际能力与运行边界。")}</p>
      <div className="settings-card">
        <h3>{t("仓库来源")}</h3>
        <code>{repo.source}</code>
        <div className="setting-row">
          <span>{t("源码版本")}</span>
          <code>{overview?.commit_sha.slice(0, 12)}</code>
        </div>
        <div className="setting-row">
          <span>{t("分析模式")}</span>
          <span>
            {overview?.manifest.llm_enabled
              ? t("源码解析与模型解释")
              : t("只读结构分析")}
          </span>
        </div>
        <div className="setting-row">
          <span>{t("定义解析")}</span>
          <span>
            {overview?.coverage.fallback_files?.length
              ? "UA Tree-sitter / TypeScript AST"
              : t("UA Tree-sitter · 多语言")}
          </span>
        </div>
        <div className="setting-row">
          <span>{t("单次文件上限")}</span>
          <span>
            {(
              overview?.manifest.analysis_options?.max_files || 1000
            ).toLocaleString(locale)}{" "}
            {t("个 · 单文件")}{" "}
            {Math.round(
              (overview?.manifest.analysis_options?.max_file_bytes || 150000) /
                1000,
            )}{" "}
            KB
          </span>
        </div>
      </div>
      <div className="settings-card">
        <h3>{t("智能能力")}</h3>
        <div className="setting-row">
          <span>{t("关键词检索")}</span>
          <span className="badge verified">{t("已启用")}</span>
        </div>
        <div className="setting-row">
          <span>{t("LLM 深度解释")}</span>
          <span className="badge neutral">
            {overview?.manifest.llm_enabled
              ? overview.manifest.models?.llm_model
              : t("此快照未启用")}
          </span>
        </div>
        <div className="setting-row">
          <span>{t("向量检索与 GraphRAG")}</span>
          <span className="badge neutral">
            {overview?.manifest.embedding_enabled
              ? overview.manifest.models?.embedding_model
              : t("此快照未启用")}
          </span>
        </div>
        <div className="setting-row">
          <span>{t("运行时 Trace")}</span>
          <span className="badge neutral">{t("未启用")}</span>
        </div>
        <p className="notice">
          {overview?.manifest.llm_enabled
            ? t(
                "Wiki 采用先规划后逐章生成的流程。每条模型结论保留引用，并标为推断。生成使用本地配置的模型服务。",
              )
            : t("当前快照保留结构摘要。配置模型后重新分析可生成新快照。")}
        </p>
      </div>
      <div className="settings-card">
        <h3>{t("数据与版本")}</h3>
        <p>
          {t(
            "快照、任务及事件保存在项目 var 目录的 SQLite 数据库。重新分析不会修改已发布快照。",
          )}
        </p>
        <p>
          {t(
            "内容与结构指纹驱动增量分析；任务按章节保存检查点，可取消后重试或在服务恢复后继续。",
          )}
        </p>
      </div>
    </div>
  );
}

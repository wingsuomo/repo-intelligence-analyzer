"use client";

import { LocaleProvider, LanguageSelector, useI18n } from "./locale-provider";
import { useDeferredValue, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { wikiTopic } from "@/lib/wiki-navigation";
import AnalysisModelPicker, { useAnalysisModel } from "./analysis-model-picker";
import dynamic from "next/dynamic";
import {
  QueryClient,
  QueryClientProvider,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  Activity,
  ArrowLeft,
  ArrowUpRight,
  BookOpen,
  Box,
  Check,
  ChevronDown,
  ChevronRight,
  ChevronsUpDown,
  CircleHelp,
  Code2,
  Command,
  Download,
  FileCode2,
  Filter,
  Folder,
  GitBranch,
  GitCompareArrows,
  Globe,
  House,
  Layers,
  LayoutGrid,
  Link2,
  List,
  LoaderCircle,
  Maximize2,
  Menu,
  MessageSquare,
  Network,
  PanelRightClose,
  PanelRightOpen,
  Plus,
  Search,
  Settings2,
  ShieldCheck,
  Sparkles,
  Terminal,
  Workflow,
  X,
} from "lucide-react";
import {
  api,
  post,
  terminal,
  snapshotLabel,
  type Repo,
  type Snapshot,
  type Overview,
  type GraphData,
  type GraphNode,
  type GraphEdge,
  type Job,
  type LocalPickerInfo,
  type LocalDirectorySelection,
} from "@/lib/api";
import EvidenceDrawer, {
  EmptyState,
  ErrorState,
  StatusBadge,
} from "./evidence-drawer";
import {
  Workspace,
  OverviewPanel,
  FlowPanel,
  WikiPanel,
  AskPanel,
  JobsPanel,
  ComparePanel,
  SettingsPanel,
} from "./content-panels";
const GraphCanvas = dynamic(() => import("./graph-canvas"), {
  ssr: false,
  loading: () => <div className="skeleton-page" />,
});
const navigation = [
  { id: "overview", label: "项目概览", icon: House },
  { id: "explore", label: "架构探索", icon: Network },
  { id: "flows", label: "执行流程", icon: Workflow },
  { id: "wiki", label: "知识 Wiki", icon: BookOpen },
  { id: "ask", label: "仓库问答", icon: MessageSquare },
  { id: "compare", label: "版本对比", icon: GitCompareArrows },
];
const titles: Record<string, [string, string]> = {
  workspace: ["工作空间", "你的代码知识，从这里开始"],
  overview: ["项目概览", "理解项目目的、组成与阅读起点"],
  explore: ["架构探索", "从系统全景，深入每一行实现"],
  flows: ["执行流程", "沿着源码，追踪入口与调用候选"],
  wiki: ["知识 Wiki", "让仓库知识有结构、有依据"],
  ask: ["仓库问答", "带着问题，寻找真实的实现证据"],
  compare: ["版本对比", "对照两个 Commit，查看结构变化"],
  jobs: ["分析任务", "查看每个阶段与持久化事件"],
  settings: ["仓库设置", "分析范围、能力与数据边界"],
};

function Brand() {
  return (
    <span className="brand-symbol" aria-hidden="true">
      <svg width="29" height="29" viewBox="0 0 30 30" fill="none">
        <path
          d="M7 8L22 7L23 22L8 23L7 8ZM7 8L23 22M22 7L8 23"
          stroke="currentColor"
          strokeWidth="1.5"
        />
        <rect x="3" y="4" width="8" height="8" rx="2" fill="currentColor" />
        <rect x="18" y="3" width="8" height="8" rx="2" fill="currentColor" />
        <rect x="19" y="18" width="8" height="8" rx="2" fill="currentColor" />
        <rect x="4" y="19" width="8" height="8" rx="2" fill="currentColor" />
      </svg>
    </span>
  );
}

export default function Workbench() {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: { staleTime: 60_000, retry: 1, refetchOnWindowFocus: false },
        },
      }),
  );
  return (
    <QueryClientProvider client={client}>
      <LocaleProvider>
        <WorkbenchInner />
      </LocaleProvider>
    </QueryClientProvider>
  );
}

function WorkbenchInner() {
  const { t, locale } = useI18n();
  const router = useRouter();
  const params = useSearchParams();
  const qc = useQueryClient();
  const requestedPage = params.get("page") || "explore";
  const page = requestedPage in titles ? requestedPage : "explore";
  const view = params.get("view") || "system";
  const level = Math.min(3, Math.max(1, Number(params.get("level")) || 1));
  const focus = params.get("focus") || "";
  const [search, setSearch] = useState("");
  const deferredSearch = useDeferredValue(search);
  const [showInferred, setShowInferred] = useState(true);
  const [edgeType, setEdgeType] = useState("");
  const [listView, setListView] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(true);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [edge, setEdge] = useState<GraphEdge | null>(null);
  const [evidenceId, setEvidenceId] = useState(params.get("evidence") || "");
  const cursor = Math.max(0, Number(params.get("cursor")) || 0);
  useEffect(() => {
    setEvidenceId(params.get("evidence") || "");
  }, [params]);
  const [modal, setModal] = useState("");
  const [toast, setToast] = useState("");
  const [layoutSeed, setLayoutSeed] = useState(0);
  const searchRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (window.matchMedia("(max-width: 850px)").matches) {
      setDrawerOpen(false);
      setListView(true);
    }
  }, []);
  const repos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<Repo[]>("/repos"),
    refetchInterval: 6000,
  });
  const requestedRepo = params.get("repo");
  const repo = requestedRepo
    ? repos.data?.find((r) => r.id === requestedRepo)
    : repos.data?.[0];
  const invalidRepo = Boolean(requestedRepo && repos.data && !repo);
  const snapshots = useQuery({
    queryKey: ["snapshots", repo?.id],
    queryFn: () => api<Snapshot[]>(`/repos/${repo!.id}/snapshots`),
    enabled: !!repo,
    refetchInterval: 6000,
  });
  const wanted = params.get("snapshot");
  const invalidSnapshot = Boolean(
    wanted && snapshots.data && !snapshots.data.some((s) => s.id === wanted),
  );
  const sid =
    invalidSnapshot || (wanted && !snapshots.data)
      ? ""
      : wanted || repo?.active_snapshot_id || "";
  const overview = useQuery({
    queryKey: ["overview", sid],
    queryFn: () => api<Overview>(`/snapshots/${sid}/overview`),
    enabled: !!sid,
  });
  const graph = useQuery({
    queryKey: [
      "graph",
      sid,
      overview.data?.graph_revision,
      view,
      level,
      focus,
      deferredSearch,
      showInferred,
      edgeType,
      cursor,
    ],
    queryFn: () =>
      api<GraphData>(
        `/snapshots/${sid}/graph?view=${view}&level=${level}&focus_node_id=${focus}&q=${encodeURIComponent(deferredSearch)}&statuses=${showInferred ? "" : "source_verified,documented,runtime_verified"}&edge_types=${edgeType}&cursor=${cursor}&limit=30&graph_revision=${overview.data?.graph_revision || ""}`,
      ),
    enabled: !!sid && page === "explore",
  });
  const jobs = useQuery({
    queryKey: ["job-summary", repo?.id],
    queryFn: () => api<Job[]>(`/jobs?repo_id=${repo!.id}`),
    enabled: !!repo,
    refetchInterval: 4000,
  });
  const running = jobs.data?.find((j) => !terminal.has(j.status));
  const nid =
    params.get("node") ||
    (page === "explore" && !params.get("evidence")
      ? (
          graph.data?.nodes.find((n) => n.name === "api/rag") ||
          graph.data?.nodes[0]
        )?.id
      : "") ||
    "";
  function navigate(changes: Record<string, string>) {
    const next = new URLSearchParams(params.toString());
    if ("repo" in changes || "snapshot" in changes) {
      for (const key of [
        "node",
        "focus",
        "entry",
        "flow",
        "component",
        "evidence",
        "cursor",
        "slug",
        "kind",
      ])
        next.delete(key);
    }
    if (
      ["page", "node", "view", "focus", "level"].some(
        (key) => key in changes,
      ) &&
      !("evidence" in changes)
    )
      next.delete("evidence");
    if (
      ["view", "focus", "level"].some((key) => key in changes) &&
      !("cursor" in changes)
    )
      next.delete("cursor");
    if (changes.node || changes.evidence) setDrawerOpen(true);
    if (repo && !next.has("repo")) next.set("repo", repo.id);
    if (sid && !next.has("snapshot") && !("repo" in changes))
      next.set("snapshot", sid);
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    if (changes.level === "1") {
      next.set("view", changes.view || "system");
      if (!("focus" in changes)) next.delete("focus");
      if (!("node" in changes)) next.delete("node");
    }
    router.push("/?" + next.toString(), { scroll: false });
    setSidebarOpen(false);
    if (changes.page || changes.snapshot || changes.repo) {
      setEdge(null);
      setEvidenceId("");
      setSearch("");
    }
  }
  function notify(message: string) {
    setToast(message);
  }
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(""), 3200);
    return () => clearTimeout(timer);
  }, [toast]);
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "k") {
        e.preventDefault();
        if (page !== "explore") navigate({ page: "explore" });
        setTimeout(() => searchRef.current?.focus(), 100);
      }
      if (e.key === "Escape") {
        setModal("");
        setSidebarOpen(false);
      }
    };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [page, params.toString(), sid]);
  function select(node: GraphNode) {
    setDrawerOpen(true);
    setEvidenceId("");
    setEdge(null);
    navigate({ node: node.id });
  }
  function expand(node: GraphNode) {
    setSearch("");
    setDrawerOpen(true);
    setEvidenceId("");
    setEdge(null);
    navigate({
      page: "explore",
      view: "code",
      node: node.id,
      focus: node.id,
      level: ["module", "component"].includes(node.kind) ? "2" : "3",
    });
  }
  function openEvidence(id: string) {
    navigate({ evidence: id, node: "" });
    setEvidenceId(id);
    setEdge(null);
    setDrawerOpen(true);
  }
  async function copyLink() {
    try {
      const next = new URL(window.location.href);
      if (repo) next.searchParams.set("repo", repo.id);
      if (sid) next.searchParams.set("snapshot", sid);
      if (nid) next.searchParams.set("node", nid);
      await navigator.clipboard.writeText(next.toString());
      notify(t("已复制快照链接"));
    } catch {
      notify(t("当前浏览器不允许复制链接"));
    }
  }
  const panel = repo
    ? { repo, sid, overview: overview.data, navigate, openEvidence, notify }
    : null;
  const withDrawer =
    drawerOpen && !!sid && ["explore", "flows", "wiki", "ask"].includes(page);
  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <button
            className="mobile-menu icon-button"
            aria-label={t("打开导航")}
            onClick={() => setSidebarOpen(!sidebarOpen)}
          >
            <Menu size={19} />
          </button>
          <button
            className="brand-home"
            onClick={() => navigate({ page: "workspace" })}
          >
            <Brand />
            <span>
              Repo<span className="brand-light">Intelligence</span>
            </span>
          </button>
          <span className="version-pill">PREVIEW</span>
        </div>
        <div className="header-context">
          <span className="header-slash">/</span>
          <div className="repo-picker">
            <GitBranch size={16} />
            <select
              aria-label={t("选择仓库")}
              value={repo?.id || ""}
              onChange={(e) =>
                navigate({
                  repo: e.target.value,
                  snapshot: "",
                  node: "",
                  focus: "",
                  level: "1",
                  page: "explore",
                })
              }
            >
              {repos.data?.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name}
                </option>
              ))}
            </select>
            <ChevronsUpDown size={13} />
          </div>
          <span className="branch-pill">
            <GitBranch size={12} />
            {overview.data?.ref === "HEAD"
              ? "HEAD"
              : overview.data?.ref.slice(0, 8) || "HEAD"}
          </span>
        </div>
        <div className="topbar-actions">
          <LanguageSelector />
          <span className="local-label">
            <span className="tiny-dot" />
            {t("本地工作空间")}
          </span>
          <button
            className="icon-button"
            aria-label={t("复制快照链接")}
            onClick={() => void copyLink()}
          >
            <Link2 size={17} />
          </button>
          <button
            className="button export-button"
            aria-label={t("导出知识库")}
            disabled={!sid}
            onClick={() => {
              if (sid)
                window.location.assign(`/api/v1/snapshots/${sid}/exports`);
            }}
          >
            <Download size={15} />
            <span>{t("导出知识库")}</span>
          </button>
          <div className="user-avatar" title={t("本地用户")}>
            U
          </div>
        </div>
      </header>
      <aside className={`sidebar ${sidebarOpen ? "mobile-open" : ""}`}>
        <button
          className="workspace-switch"
          onClick={() => navigate({ page: "workspace" })}
        >
          <span className="workspace-icon">
            <LayoutGrid size={17} />
          </span>
          <span>
            {t("我的工作空间")}
            <small>
              {repos.data?.length || 0} {t(" 个仓库")}
            </small>
          </span>
          <ChevronDown size={14} />
        </button>
        <button className="new-repo-button" onClick={() => setModal("import")}>
          <Plus size={15} />
          {t("导入仓库")}
          <span>+</span>
        </button>
        <div className="nav-label">{t("探索仓库")}</div>
        <nav aria-label={t("主要导航")}>
          {navigation.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              className={page === id ? "active" : ""}
              onClick={() => navigate({ page: id })}
            >
              <Icon size={18} />
              <span>{t(label)}</span>
              {id === "ask" && <span className="nav-tag">LOCAL</span>}
              {id === "explore" && page === id && (
                <span className="nav-active-dot" />
              )}
            </button>
          ))}
        </nav>
        <div className="nav-divider" />
        <div className="nav-label">{t("管理")}</div>
        <nav aria-label={t("仓库管理")}>
          <button
            className={page === "jobs" ? "active" : ""}
            onClick={() => navigate({ page: "jobs" })}
          >
            <Activity size={18} />
            <span>{t("分析任务")}</span>
            {running && <span className="running-dot" />}
          </button>
          <button
            className={page === "settings" ? "active" : ""}
            onClick={() => navigate({ page: "settings" })}
          >
            <Settings2 size={18} />
            <span>{t("仓库设置")}</span>
          </button>
        </nav>
        <div className="sidebar-bottom">
          <div className="trust-card">
            <ShieldCheck size={20} />
            <h4>{t("以证据理解代码")}</h4>
            <p>
              {t("每一条引用，都回到")}
              <br />
              {t("真实版本的源码。")}
            </p>
            <button onClick={() => setModal("help")}>
              {t("了解分析边界 ")}
              <ArrowUpRight size={13} />
            </button>
          </div>
          <button className="sidebar-help" onClick={() => setModal("help")}>
            <CircleHelp size={17} />
            <span>{t("使用指南")}</span>
            <span>?</span>
          </button>
        </div>
      </aside>
      <div className="workspace-body">
        <div className="page-heading">
          <div>
            <div className="breadcrumbs">
              <span>{t("工作空间")}</span>
              <ChevronRight size={12} />
              <span>{repo?.name || t("仓库")}</span>
              <ChevronRight size={12} />
              <span>{t(titles[page]?.[0] || "")}</span>
            </div>
            <div className="heading-line">
              <h1>{t(titles[page]?.[0] || "架构探索")}</h1>
              <p>{t(titles[page]?.[1] || "")}</p>
            </div>
          </div>
          <div className="heading-actions">
            {sid && (
              <div className="snapshot-picker">
                <GitBranch size={14} />
                <select
                  aria-label={t("选择快照")}
                  value={sid}
                  onChange={(e) => {
                    setEdge(null);
                    setEvidenceId("");
                    navigate({
                      snapshot: e.target.value,
                      node: "",
                      focus: "",
                      level: "1",
                    });
                  }}
                >
                  {snapshots.data?.map((s) => (
                    <option key={s.id} value={s.id}>
                      {snapshotLabel(s, locale)}
                    </option>
                  ))}
                </select>
                <ChevronDown size={13} />
              </div>
            )}
            {["explore", "wiki", "flows", "ask"].includes(page) && (
              <button
                className="icon-button drawer-toggle"
                aria-label={drawerOpen ? t("隐藏详情面板") : t("显示详情面板")}
                onClick={() => setDrawerOpen(!drawerOpen)}
              >
                {drawerOpen ? (
                  <PanelRightClose size={19} />
                ) : (
                  <PanelRightOpen size={19} />
                )}
              </button>
            )}
          </div>
        </div>
        <div className="workbench-main">
          <main
            className={`main-surface ${page === "explore" ? "explorer-surface" : ""}`}
          >
            {repos.isError ? (
              <ErrorState
                error={repos.error}
                retry={() => void repos.refetch()}
              />
            ) : page === "workspace" ? (
              <Workspace
                repos={repos.data || []}
                navigate={navigate}
                onImport={() => setModal("import")}
              />
            ) : invalidRepo ? (
              <ErrorState
                error={new Error(t("此仓库不存在，请返回工作空间选择仓库。"))}
                retry={() =>
                  navigate({
                    repo: "",
                    snapshot: "",
                    node: "",
                    focus: "",
                    page: "workspace",
                  })
                }
              />
            ) : invalidSnapshot ? (
              <ErrorState
                error={
                  new Error(
                    t(
                      "此快照不存在或不属于当前仓库。为避免版本混用，已停止加载。",
                    ),
                  )
                }
                retry={() =>
                  navigate({ snapshot: "", node: "", focus: "", level: "1" })
                }
              />
            ) : snapshots.isError ? (
              <ErrorState
                error={snapshots.error}
                retry={() => void snapshots.refetch()}
              />
            ) : overview.isError ? (
              <ErrorState
                error={overview.error}
                retry={() => void overview.refetch()}
              />
            ) : !repo ? (
              <div className="skeleton-page" />
            ) : !sid && page !== "jobs" ? (
              <div className="waiting-panel">
                <div className="loading-orbit">
                  <LoaderCircle size={28} />
                </div>
                <h2>{t("正在建立第一张代码地图")}</h2>
                <p>{t("读取固定 Commit、解析结构并校验证据。")}</p>
                <button
                  className="button"
                  onClick={() => navigate({ page: "jobs" })}
                >
                  {t("查看分析进度")}
                </button>
              </div>
            ) : (
              <>
                {page === "explore" && (
                  <>
                    <div className="explorer-tabs">
                      <div>
                        {[
                          { id: "system", label: t("系统视图"), icon: Network },
                          { id: "code", label: t("代码视图"), icon: Code2 },
                          { id: "flow", label: t("执行流程"), icon: Workflow },
                          {
                            id: "concept",
                            label: t("原理与机制"),
                            icon: Sparkles,
                          },
                        ].map(({ id, label, icon: Icon }) => (
                          <button
                            key={id}
                            className={view === id ? "active" : ""}
                            onClick={() => {
                              if (id === "flow") navigate({ page: "flows" });
                              else if (id === "concept")
                                navigate(wikiTopic("mechanism"));
                              else {
                                setSearch("");
                                navigate({
                                  view: id,
                                  level: id === "system" ? "1" : "2",
                                  focus: "",
                                  node: "",
                                });
                              }
                            }}
                          >
                            <Icon size={16} />
                            {label}
                          </button>
                        ))}
                      </div>
                      <div className="view-controls">
                        <button
                          className={!listView ? "active" : ""}
                          aria-label={t("图谱视图")}
                          onClick={() => setListView(false)}
                        >
                          <Network size={16} />
                        </button>
                        <button
                          className={listView ? "active" : ""}
                          aria-label={t("节点列表视图")}
                          onClick={() => setListView(true)}
                        >
                          <List size={16} />
                        </button>
                      </div>
                    </div>
                    <div className="graph-toolbar">
                      <div className="graph-search">
                        <Search size={15} />
                        <input
                          ref={searchRef}
                          aria-label={t("搜索节点")}
                          placeholder={t("搜索模块、文件或符号…")}
                          value={search}
                          onChange={(e) => {
                            setSearch(e.target.value);
                            if (cursor) navigate({ cursor: "" });
                          }}
                        />
                        {search ? (
                          <button
                            aria-label={t("清空搜索")}
                            className="icon-button"
                            onClick={() => setSearch("")}
                          >
                            <X size={13} />
                          </button>
                        ) : (
                          <kbd>⌘ K</kbd>
                        )}
                      </div>
                      <div className="toolbar-select">
                        <Layers size={14} />
                        <select
                          aria-label={t("图谱层级")}
                          value={level}
                          onChange={(e) =>
                            navigate({
                              level: e.target.value,
                              focus: "",
                              node: "",
                              view:
                                Number(e.target.value) === 1
                                  ? "system"
                                  : "code",
                            })
                          }
                        >
                          <option value="1">{t("L1 · 系统组件")}</option>
                          <option value="2">{t("L2 · 文件")}</option>
                          <option value="3">{t("L3 · 符号")}</option>
                        </select>
                      </div>
                      <div className="toolbar-select edge-select">
                        <Filter size={14} />
                        <select
                          aria-label={t("关系类型")}
                          value={edgeType}
                          onChange={(e) => setEdgeType(e.target.value)}
                        >
                          <option value="">{t("全部关系")}</option>
                          <option value="depends_on">{t("组件依赖")}</option>
                          <option value="reads_from">{t("数据读取")}</option>
                          <option value="writes_to">{t("数据写入")}</option>
                          <option value="serves">{t("服务关系")}</option>
                          <option value="imports">{t("导入依赖")}</option>
                          <option value="calls">{t("候选调用")}</option>
                          <option value="contains">{t("包含关系")}</option>
                        </select>
                      </div>
                      <label className="uncertainty-toggle">
                        <input
                          type="checkbox"
                          checked={showInferred}
                          onChange={(e) => setShowInferred(e.target.checked)}
                        />
                        <span />
                        {t("显示推断")}
                      </label>
                    </div>
                    {focus && (
                      <div className="drill-breadcrumb">
                        <button
                          onClick={() =>
                            navigate({
                              focus: "",
                              level: "1",
                              view: "system",
                              node: "",
                            })
                          }
                        >
                          <ArrowLeft size={13} />
                          {t("返回系统视图")}
                        </button>
                        <span>
                          {t("当前展开：")}
                          {overview.data?.modules.find(
                            (node) => node.id === focus,
                          )?.name ||
                            graph.data?.nodes.find((node) => node.id === focus)
                              ?.file_path ||
                            graph.data?.nodes[0]?.module ||
                            t("选定实体")}
                        </span>
                      </div>
                    )}
                    {graph.isLoading ? (
                      <div className="skeleton-graph">
                        <div />
                        <div />
                        <div />
                        <div />
                        <div />
                        <div />
                      </div>
                    ) : graph.isError ? (
                      <ErrorState
                        error={graph.error}
                        retry={() => void graph.refetch()}
                      />
                    ) : !graph.data?.nodes.length ? (
                      <EmptyState
                        title={t("这里还没有匹配的节点")}
                        description={t(
                          "尝试清空搜索、切换层级，或查看支持语言的文件。",
                        )}
                      />
                    ) : listView ? (
                      <div
                        className="node-list scroll-page"
                        role="region"
                        aria-label={t("可访问节点列表")}
                      >
                        {graph.data.nodes.map((n) => (
                          <button
                            aria-label={t("选择节点 {0}", { 0: n.name })}
                            key={n.id}
                            onClick={() => select(n)}
                            onDoubleClick={() => expand(n)}
                            className={nid === n.id ? "selected" : ""}
                          >
                            <span className="list-node-icon">
                              {["module", "component"].includes(n.kind) ? (
                                <Box size={19} />
                              ) : (
                                <FileCode2 size={19} />
                              )}
                            </span>
                            <div>
                              <strong>{n.name}</strong>
                              <small>
                                {["module", "component"].includes(n.kind)
                                  ? t("{0} 个文件 · {1} 个符号", {
                                      0: n.file_count,
                                      1: n.symbol_count,
                                    })
                                  : n.file_path}
                              </small>
                            </div>
                            <StatusBadge status={n.status} />
                            <ChevronRight size={15} />
                          </button>
                        ))}
                      </div>
                    ) : (
                      <GraphCanvas
                        graph={graph.data}
                        selected={nid}
                        onSelect={select}
                        onExpand={expand}
                        onEdge={(e) => {
                          setEdge(e);
                          setEvidenceId("");
                          setDrawerOpen(true);
                          navigate({ node: e.source_id });
                        }}
                        layoutKey={`${sid}-${level}-${focus}-${layoutSeed}`}
                      />
                    )}
                    {view === "system" &&
                      level === 1 &&
                      overview.data &&
                      !overview.data.system_summary && (
                        <div className="truncation-note">
                          {t(
                            "此历史快照仅有目录依赖分组；选择新版快照可查看语义架构。",
                          )}
                        </div>
                      )}
                    {graph.data && (graph.data.truncated || cursor > 0) && (
                      <div className="truncation-note compact-pagination">
                        <button
                          disabled={!cursor}
                          onClick={() =>
                            navigate({
                              cursor: String(Math.max(0, cursor - 30)),
                              node: "",
                            })
                          }
                        >
                          {t("上一页")}
                        </button>
                        <span>
                          {cursor + 1}–{cursor + graph.data.nodes.length} /{" "}
                          {graph.data.total_nodes}{" "}
                          {t(" 个节点 · 仅显示本页端点之间的边")}
                        </span>
                        <button
                          disabled={graph.data.next_cursor == null}
                          onClick={() =>
                            navigate({
                              cursor: String(graph.data!.next_cursor),
                              node: "",
                            })
                          }
                        >
                          {t("下一页")}
                        </button>
                      </div>
                    )}
                    {view === "system" && overview.data?.system_summary && (
                      <div className="truncation-note semantic-coverage">
                        {t("主要实现归类")}{" "}
                        {
                          overview.data.system_summary.coverage
                            .assigned_implementation_files
                        }{" "}
                        /{" "}
                        {
                          overview.data.system_summary.coverage
                            .implementation_files
                        }{" "}
                        {t(
                          "个文件（不含测试、示例、文档和脚本）；全部索引文件归类",
                        )}{" "}
                        {overview.data.system_summary.coverage.assigned_files} /{" "}
                        {overview.data.system_summary.coverage.indexed_files}{" "}
                        {t(" · 职责与聚合依赖标为推断")}
                        {!!overview.data.system_summary.limitations.length && (
                          <details>
                            <summary>{t("语义架构的已知边界")}</summary>
                            {overview.data.system_summary.limitations.map(
                              (item) => (
                                <p key={item}>{item}</p>
                              ),
                            )}
                          </details>
                        )}
                        {!!overview.data.system_summary.coverage
                          .unassigned_implementation_files.length && (
                          <details>
                            <summary>{t("查看尚未归类的主要实现文件")}</summary>
                            {overview.data.system_summary.coverage.unassigned_implementation_files.map(
                              (path) => (
                                <div key={path}>{path}</div>
                              ),
                            )}
                          </details>
                        )}
                      </div>
                    )}
                    <button
                      className="ask-dock"
                      onClick={() => navigate({ page: "ask" })}
                    >
                      <span className="ask-dock-icon">
                        <Sparkles size={17} />
                      </span>
                      <span>
                        {t("对这个仓库有什么疑问？")}
                        <small>{t("查找实现入口，回到源码核对")}</small>
                      </span>
                      <MessageSquare size={17} />
                    </button>
                  </>
                )}
                {page === "overview" && panel && <OverviewPanel {...panel} />}
                {page === "flows" && panel && <FlowPanel {...panel} />}
                {page === "wiki" && panel && (
                  <WikiPanel {...panel} slug={params.get("slug") || ""} />
                )}
                {page === "ask" && panel && <AskPanel {...panel} />}
                {page === "jobs" && panel && <JobsPanel {...panel} />}
                {page === "compare" && panel && <ComparePanel {...panel} />}
                {page === "settings" && panel && <SettingsPanel {...panel} />}
              </>
            )}
          </main>
          {withDrawer && (
            <EvidenceDrawer
              sid={sid}
              nid={evidenceId ? "" : nid}
              edge={edge}
              evidenceId={evidenceId}
              onClose={() => setDrawerOpen(false)}
              onSelect={(id) => {
                setEvidenceId("");
                setEdge(null);
                navigate({ node: id });
              }}
              onExpand={expand}
              navigate={navigate}
              openEvidence={openEvidence}
              notify={notify}
            />
          )}
        </div>
        <footer className="statusbar">
          <div>
            <span className={`status-dot ${running ? "busy" : ""}`} />
            <span>
              {running
                ? t("正在分析仓库")
                : overview.data
                  ? t("当前快照已发布")
                  : t("正在加载快照")}
            </span>
            <span className="footer-divider" />
            <span>
              <ShieldCheck size={12} />
              {overview.data?.evidence_count.toLocaleString(locale) || "—"}{" "}
              {t(" 条源码证据")}
            </span>
          </div>
          <div>
            <span>
              {overview.data?.manifest.inferred_edges || 0} {t(" 条推断关系")}
            </span>
            <span className="footer-divider" />
            <span>{t("固定版本 · 源码证据")}</span>
            <span className="footer-version">v0.4.1</span>
          </div>
        </footer>
      </div>
      {modal && (
        <div
          className="modal-backdrop"
          onClick={(e) => {
            if (e.target === e.currentTarget) setModal("");
          }}
        >
          <div
            className="modal"
            role="dialog"
            aria-modal="true"
            aria-label={modal === "import" ? t("导入仓库") : t("使用指南")}
            onKeyDown={(e) => {
              if (e.key === "Tab") {
                const items = Array.from(
                  e.currentTarget.querySelectorAll<HTMLElement>(
                    "button:not(:disabled), input, select, a[href]",
                  ),
                );
                if (e.shiftKey && document.activeElement === items[0]) {
                  e.preventDefault();
                  items.at(-1)?.focus();
                } else if (
                  !e.shiftKey &&
                  document.activeElement === items.at(-1)
                ) {
                  e.preventDefault();
                  items[0]?.focus();
                }
              }
            }}
          >
            <button
              className="modal-close icon-button"
              aria-label={t("关闭对话框")}
              onClick={() => setModal("")}
            >
              <X size={19} />
            </button>
            {modal === "import" ? (
              <ImportForm
                onDone={(r, j) => {
                  setModal("");
                  void qc.invalidateQueries({ queryKey: ["repos"] });
                  navigate({
                    repo: r.id,
                    snapshot: "",
                    node: "",
                    focus: "",
                    level: "1",
                    page: "jobs",
                  });
                  notify(t("仓库已导入，分析任务已开始"));
                }}
              />
            ) : (
              <>
                <div className="modal-icon">
                  <ShieldCheck size={25} />
                </div>
                <h2>{t("从地图，到代码。")}</h2>
                <p className="muted">{t("一条可以核对的仓库阅读路径。")}</p>
                <ol className="help-list">
                  <li>
                    <strong>{t("看全景")}</strong>
                    <p>
                      {t(
                        "系统图展示有源码依据的语义组件，可展开成员文件。职责与组件关系标为推断。",
                      )}
                    </p>
                  </li>
                  <li>
                    <strong>{t("逐层展开")}</strong>
                    <p>
                      {t(
                        "双击模块进入文件，双击文件查看定义。也可以切换节点列表使用键盘操作。",
                      )}
                    </p>
                  </li>
                  <li>
                    <strong>{t("核对证据")}</strong>
                    <p>
                      {t(
                        "选中节点或关系，在右侧打开固定 Commit 的源码。推断关系使用虚线，不能作为已证明的运行行为。",
                      )}
                    </p>
                  </li>
                </ol>
                <p className="notice">
                  {t(
                    "配置模型后，新快照会生成带引用的 Wiki 和业务流程，并支持混合检索问答。 静态候选与模型解释分别标注；尚未采集运行时 Trace。",
                  )}
                </p>
                <button
                  autoFocus
                  className="button primary full"
                  onClick={() => setModal("")}
                >
                  {t("开始探索")}
                </button>
              </>
            )}
          </div>
        </div>
      )}
      {toast && (
        <div className="toast" role="status">
          <Check size={16} />
          {toast}
        </div>
      )}
    </div>
  );
}
function InfoMark() {
  return <span className="info-mark">i</span>;
}
function ImportForm({ onDone }: { onDone: (repo: Repo, job: Job) => void }) {
  const { t, locale } = useI18n();
  const analysis = useAnalysisModel();
  const [mode, setMode] = useState("local");
  const [source, setSource] = useState("");
  const [ref, setRef] = useState("HEAD");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [picking, setPicking] = useState(false);
  const picker = useQuery({
    queryKey: ["directory-picker"],
    queryFn: () => api<LocalPickerInfo>("/local/directory-picker"),
  });
  async function chooseDirectory() {
    setPicking(true);
    setError("");
    try {
      const selection = await post<LocalDirectorySelection>(
        "/local/directory-picker",
      );
      if (!selection.cancelled && selection.path) setSource(selection.path);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setPicking(false);
    }
  }
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (busy || picking || !analysis.ready) return;
    setBusy(true);
    setError("");
    try {
      const repo = await post<Repo>("/repos", { source });
      const job = await post<Job>(`/repos/${repo.id}/analyses`, {
        ref,
        model: analysis.model || undefined,
      });
      onDone(repo, job);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form onSubmit={submit}>
      <div className="modal-icon">
        <GitBranch size={25} />
      </div>
      <h2>{t("导入一个仓库")}</h2>
      <p className="muted">{t("把项目变成可以探索、核对的代码地图。")}</p>
      <div className="segmented-control">
        {[
          ["local", t("本地目录"), Folder],
          ["git", t("Git 仓库"), Globe],
        ].map(([id, label, Icon]) => {
          const I = Icon as typeof Folder;
          return (
            <button
              type="button"
              disabled={busy || picking}
              key={id as string}
              className={mode === id ? "active" : ""}
              onClick={() => {
                setMode(id as string);
                setSource("");
              }}
            >
              <I size={16} />
              {label as string}
            </button>
          );
        })}
      </div>
      <div className="form-label">
        <label htmlFor="repository-source">
          {mode === "local" ? t("仓库目录") : t("公开仓库 URL")}
        </label>
        <div className="directory-input">
          <input
            id="repository-source"
            autoFocus
            required
            value={source}
            onChange={(e) => setSource(e.target.value)}
            placeholder={
              mode === "local"
                ? `${picker.data?.start_directory || "~"}/your-repo`
                : "https://github.com/owner/repository"
            }
          />
          {mode === "local" && (
            <button
              type="button"
              className="button secondary"
              disabled={busy || picking || !picker.data?.supported}
              onClick={() => void chooseDirectory()}
            >
              {picking ? (
                <LoaderCircle size={16} className="spin" />
              ) : (
                <Folder size={16} />
              )}
              {picking ? t("等待选择…") : t("选择文件夹")}
            </button>
          )}
        </div>
        {mode === "local" && (
          <small className="directory-hint" role="status">
            {picking
              ? t("已请求打开系统目录窗口，请选择仓库或取消。")
              : picker.data?.supported
                ? t("打开本机系统窗口，选择包含 .git 的仓库目录。")
                : picker.isPending
                  ? t("正在检查目录选择功能…")
                  : t("当前无法打开系统窗口，可直接填写目录路径。")}
            {picker.data && (
              <span>
                {picker.data.allowed_root
                  ? t("允许目录：{0}", { 0: picker.data.allowed_root })
                  : t("可选择电脑上任意位置的 Git 仓库，需有读取权限。")}
              </span>
            )}
          </small>
        )}
      </div>
      <label className="form-label">
        {t("分支或 Commit")}
        <input
          required
          value={ref}
          onChange={(e) => setRef(e.target.value)}
          placeholder="HEAD"
        />
      </label>
      <AnalysisModelPicker selection={analysis} disabled={busy || picking} />
      <p className="privacy-note">
        <ShieldCheck size={15} />
        {t("只读取已提交代码，不执行仓库脚本。分析结果固定到 Commit。")}
      </p>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      <button
        className="button primary full"
        disabled={busy || picking || !source.trim() || !analysis.ready}
      >
        {busy ? <LoaderCircle size={17} /> : <Plus size={17} />}{" "}
        {busy ? t("正在创建任务…") : t("开始分析")}
      </button>
    </form>
  );
}

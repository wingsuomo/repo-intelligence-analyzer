import type { components } from "./schema";
export type GraphNode = Required<components["schemas"]["SymbolNode"]>;
export type GraphEdge = components["schemas"]["RelationEdge"];
export type GraphData = Omit<
  components["schemas"]["GraphResponse"],
  "nodes"
> & { nodes: GraphNode[] };
export type Evidence = components["schemas"]["Evidence"];
export type WikiPage = Omit<
  components["schemas"]["WikiPage"],
  "related_nodes"
> & { related_nodes: GraphNode[] };
export type CatalogItem = components["schemas"]["CatalogItem"];
export type RelatedResources = Omit<
  components["schemas"]["RelatedResources"],
  "nodes"
> & { nodes: GraphNode[] };
export type EntryPoints = components["schemas"]["EntryPointResponse"];
export type Trace = Omit<
  components["schemas"]["FlowTrace"],
  "nodes" | "entry" | "steps"
> & {
  nodes: GraphNode[];
  entry: GraphNode;
  steps: {
    source: GraphNode;
    target: GraphNode;
    edge: GraphEdge;
    depth: number;
  }[];
};
export type Snapshot = {
  id: string;
  repo_id: string;
  commit_sha: string;
  graph_revision: string;
  ref: string;
  created_at: string;
  warnings: string[];
};
export function snapshotLabel(snapshot: Snapshot, locale: string = "zh-CN"): string {
  return `${snapshot.commit_sha.slice(0, 8)} · ${new Date(snapshot.created_at).toLocaleString(locale, { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" })}`;
}
export type Coverage = {
  total_files: number;
  indexed_files: number;
  parsed_files: number;
  supported_files: number;
  skipped_files: number;
  unsupported_languages: Record<string, number>;
  parse_errors: { path: string; message: string }[];
  skipped_details?: { path: string; reason: string; size_bytes: number }[];
  parser_backends?: Record<string, number>;
  fallback_files?: {
    path: string;
    backend: { name: string; version: string };
    reason: string;
  }[];
};
export type Repo = {
  id: string;
  name: string;
  source: string;
  active_snapshot_id: string | null;
  commit_sha: string | null;
  purpose: string;
  languages: Record<string, number>;
  coverage: Coverage | null;
  warnings: string[];
  analyzed_at?: string;
};
export type Overview = Snapshot & {
  purpose: string;
  node_count: number;
  edge_count: number;
  evidence_count: number;
  modules: GraphNode[];
  system_summary?: {
    components: number;
    coverage: {
      assigned_files: number;
      indexed_files: number;
      unassigned_files: string[];
      implementation_files: number;
      assigned_implementation_files: number;
      unassigned_implementation_files: string[];
    };
    limitations: string[];
  } | null;
  coverage: Coverage;
  languages: Record<string, number>;
  parser_version: string;
  retrieval?: {
    mode: string;
    chunks: number;
    embedded_chunks: number;
    reused_embeddings: number;
    embedding_model: string;
  };
  architecture_layers?: {
    name: string;
    description?: string;
    files: string[];
    status: string;
  }[];
  explanations?: {
    id: string;
    kind: string;
    title: string;
    claims: { text: string; evidence_ids: string[] }[];
    limitations: string[];
  }[];
  incremental?: {
    reused_files: number;
    recomputed_files: number;
    reused_chapters: string[];
    regenerated_chapters: string[];
    affected_files: string[];
  };
  manifest: {
    llm_enabled: boolean;
    embedding_enabled: boolean;
    inferred_edges: number;
    analysis_mode?: string;
    models?: {
      llm_model: string;
      llm_provider: string;
      embedding_model: string;
      embedding_provider: string;
    };
    analysis_options?: { max_files: number; max_file_bytes: number };
  };
};
export type Job = {
  id: string;
  model?: { id: string; provider: string };
  job_id: string;
  repo_id: string;
  status: string;
  stage: string;
  snapshot_id: string | null;
  ref: string;
  done: number | null;
  total: number | null;
  created_at: string;
  finished_at?: string;
  error?: string;
  warnings?: string[];
  events?: {
    seq: number;
    stage: string;
    event: string;
    done?: number;
    total?: number;
  }[];
};
export type Source = {
  snapshot_id: string;
  commit_sha: string;
  path: string;
  start_line: number;
  end_line: number;
  total_lines: number;
  content: string;
  content_hash: string;
};
export type Flow = {
  id: string;
  name: string;
  entry: GraphNode | null;
  description: string;
  flow_kind: string;
  truncated: boolean;
  narrative_steps?: {
    index: number;
    label: string;
    detail: string;
    kind: string;
    next: number[];
    evidence_id: string;
    status: string;
  }[];
  limitations?: string[];
  steps: {
    edge: GraphEdge;
    source: GraphNode;
    target: GraphNode;
    depth: number;
  }[];
};
export type Answer = {
  question_id: string;
  model?: { id: string; provider: string } | null;
  mode: string;
  answer: string;
  warnings: string[];
  claims: {
    text: string;
    status: string;
    evidence_ids: string[];
    node_id?: string;
  }[];
};
export type QuestionModels = components["schemas"]["QuestionModels"];
export type LocalPickerInfo = components["schemas"]["LocalPickerInfo"];
export type LocalDirectorySelection =
  components["schemas"]["LocalDirectorySelection"];
export const terminal = new Set([
  "COMPLETED",
  "PARTIAL",
  "FAILED",
  "CANCELLED",
]);
export const stageNames: Record<string, string> = {
  SUBMITTED: "等待调度",
  FETCHING: "固定仓库版本",
  SCANNING: "读取源码",
  PARSING: "解析结构",
  INDEXING: "构建混合检索索引",
  ANALYZING: "整理结构摘要",
  ARCHITECTURE: "构建语义架构",
  CATALOG: "规划 Wiki 章节",
  DOCUMENTING: "逐章生成与校验",
  FLOWING: "生成业务流程",
  VALIDATING: "校验证据",
  PUBLISHING: "发布快照",
  COMPLETED: "分析完成",
  PARTIAL: "部分完成",
  FAILED: "分析失败",
  CANCELLED: "已取消",
  CANCEL_REQUESTED: "取消中",
};
export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch("/api/v1" + path, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(
      body?.error?.message ||
        body?.detail?.[0]?.msg ||
        `请求失败 (${response.status})`,
    );
  }
  return response.json();
}
export function post<T>(path: string, body: unknown = {}): Promise<T> {
  return api<T>(path, { method: "POST", body: JSON.stringify(body) });
}

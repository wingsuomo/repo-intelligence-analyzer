from typing import Literal
from pydantic import BaseModel, Field

Status = Literal['source_verified', 'documented', 'runtime_verified', 'inferred', 'unverified', 'rejected']


class SourceRange(BaseModel):
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)


class Evidence(BaseModel):
    id: str
    snapshot_id: str
    file_path: str
    range: SourceRange
    content_hash: str
    method: str
    verification: Literal['source_located', 'stale'] = 'source_located'


class SymbolNode(BaseModel):
    id: str
    snapshot_id: str
    kind: str
    name: str
    qualified_name: str = ''
    symbol_identity: str = ''
    file_path: str
    range: SourceRange
    parent_id: str | None = None
    summary: str
    status: Status = 'source_verified'
    evidence_ids: list[str] = []
    module: str
    language: str = ''
    file_count: int = 0
    symbol_count: int = 0
    component_type: str = ''
    member_ids: list[str] = Field(default_factory=list)


class RelationEdge(BaseModel):
    id: str
    source_id: str
    target_id: str
    kind: str
    status: Status
    evidence_ids: list[str]
    reason: str = ''
    underlying_edge_ids: list[str] = Field(default_factory=list)


class GraphResponse(BaseModel):
    snapshot_id: str
    commit_sha: str
    graph_revision: str
    view: str
    level: int
    nodes: list[SymbolNode]
    edges: list[RelationEdge]
    total_nodes: int
    truncated: bool
    warnings: list[str] = []
    next_cursor: int | None = None


class CatalogItem(BaseModel):
    slug: str
    title: str
    kind: str


class ArtifactLink(CatalogItem):
    reason: str
    evidence_ids: list[str]


class RelatedResources(BaseModel):
    snapshot_id: str
    nodes: list[SymbolNode]
    pages: list[ArtifactLink]
    total_nodes: int
    next_cursor: int | None = None


class EntryPoint(BaseModel):
    node_id: str
    name: str
    file_path: str
    kind: Literal['http', 'cli', 'event', 'pipeline', 'function']
    reason: str
    status: Status = 'inferred'
    evidence_ids: list[str]


class EntryPointResponse(BaseModel):
    snapshot_id: str
    items: list[EntryPoint]
    total: int
    next_cursor: int | None = None


class TraceStep(BaseModel):
    source: SymbolNode
    target: SymbolNode
    edge: RelationEdge
    depth: int


class TraceBoundary(BaseModel):
    node_id: str
    reason: str
    detail: str


class FlowTrace(BaseModel):
    id: str
    snapshot_id: str
    commit_sha: str
    graph_revision: str
    name: str
    entry: SymbolNode
    flow_kind: Literal['static_candidate'] = 'static_candidate'
    status: Status = 'inferred'
    description: str
    nodes: list[SymbolNode]
    edges: list[RelationEdge]
    steps: list[TraceStep]
    truncated: bool
    boundaries: list[TraceBoundary]
    limitations: list[str]
    max_depth: int
    node_limit: int


class RepoInput(BaseModel):
    source: str = Field(min_length=1, max_length=2048)


class AnalysisInput(BaseModel):
    ref: str = Field(default='HEAD', min_length=1, max_length=120, pattern=r'^[A-Za-z0-9_./~^\-]+$')
    model: str | None = Field(default=None, min_length=1, max_length=200)


class QuestionInput(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    model: str | None = Field(default=None, min_length=1, max_length=200)


class QuestionModel(BaseModel):
    id: str
    label: str


class QuestionModels(BaseModel):
    provider: str
    default_model: str | None
    models: list[QuestionModel]
    source: Literal['configured', 'codex_cache']


class LocalPickerInfo(BaseModel):
    supported: bool
    allowed_root: str | None
    start_directory: str


class LocalDirectorySelection(BaseModel):
    path: str | None
    cancelled: bool


class WikiPage(BaseModel):
    snapshot_id: str | None = None
    commit_sha: str | None = None
    graph_revision: str | None = None
    slug: str
    title: str
    markdown: str
    evidence_ids: list[str]
    mode: str = 'deterministic_summary'
    kind: str = 'other'
    related_nodes: list[SymbolNode] = Field(default_factory=list)
    related_total: int = 0

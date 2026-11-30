"""Read committed blobs, parse without execution, publish evidence-backed IR."""
import hashlib
import json
import os
import re
import subprocess
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from .models import Evidence, RelationEdge, SymbolNode
from services.analyzer_py.structure import parse_sources, PARSER_VERSION
from services.analyzer_py.relations import resolve_relations

ROOT = Path(__file__).resolve().parents[2]
EXTENSIONS = {'.py': 'Python', '.ts': 'TypeScript', '.tsx': 'TypeScript', '.js': 'JavaScript', '.jsx': 'JavaScript', '.mjs': 'JavaScript', '.cs': 'C#', '.go': 'Go', '.rs': 'Rust', '.java': 'Java', '.md': 'Markdown', '.json': 'JSON', '.yaml': 'YAML', '.yml': 'YAML', '.toml': 'TOML', '.css': 'CSS'}
IGNORE = {'node_modules', '.git', '.next', 'dist', 'build', 'vendor', '.venv', 'venv', 'public', 'assets', 'screenshots', 'Migrations', 'READMEs', 'translations'}
LOCKFILES = {'package-lock.json', 'pnpm-lock.yaml', 'yarn.lock', 'poetry.lock', 'uv.lock'}
EXTENSIONS.update({'.c':'C','.h':'C','.cpp':'C++','.hpp':'C++','.rb':'Ruby','.php':'PHP',
                   '.kt':'Kotlin','.swift':'Swift','.scala':'Scala','.dart':'Dart',
                   '.sql':'SQL','.proto':'Protobuf','.tf':'Terraform','.graphql':'GraphQL',
                   '.sh':'Shell','.txt':'Text','.csproj':'XML','.sln':'Text','.mjs':'JavaScript','.cjs':'JavaScript'})
SCAN_OPTIONS = {'max_files': 10000, 'max_file_bytes': 512000}


def uid(prefix, *values):
    return prefix + '_' + hashlib.sha256('\0'.join(map(str, values)).encode()).hexdigest()[:20]


def now():
    return datetime.now(timezone.utc).isoformat()


def git(path, *args):
    result = subprocess.run(['git', '-C', str(path), *args], capture_output=True, timeout=90)
    if result.returncode:
        raise ValueError(result.stderr.decode(errors='replace')[:500])
    return result.stdout


def module_for(path):
    parts = path.split('/')
    if len(parts) <= 1:
        return 'project'
    return '/'.join(parts[:2]) if len(parts) > 2 else parts[0]


def read_blobs(repo_path, commit, stage, options=None, skipped=None):
    options = options or SCAN_OPTIONS
    skipped = [] if skipped is None else skipped
    inventory = []
    for entry in git(repo_path, 'ls-tree', '-r', '-l', '-z', commit).split(b'\0'):
        if not entry:
            continue
        meta, filename = entry.split(b'\t', 1)
        mode, kind, oid, size = meta.decode().split()
        path = filename.decode('utf-8', errors='replace')
        if kind != 'blob' or mode == '120000' or any(p in IGNORE for p in path.split('/')):
            continue
        if (PurePosixPath(path).suffix not in EXTENSIONS and PurePosixPath(path).name not in {'Dockerfile','Makefile'}) or PurePosixPath(path).name in LOCKFILES or PurePosixPath(path).name.startswith('.env'):
            continue
        inventory.append((path, oid, int(size)))
    selected = []
    for path, oid, size in inventory:
        reason = ('file_too_large' if size > options['max_file_bytes'] else
                  'file_count_limit' if len(selected) >= options['max_files'] else None)
        if reason:
            skipped.append(dict(path=path, reason=reason, size_bytes=size))
        else:
            selected.append((path, oid, size))
    if not selected:
        return {}, len(inventory)
    # cat-file batch returns exact committed blobs; working-tree edits are excluded.
    process = subprocess.run(['git', '-C', str(repo_path), 'cat-file', '--batch'], input=('\n'.join(oid for _, oid, _ in selected) + '\n').encode(), capture_output=True, timeout=90)
    if process.returncode:
        raise ValueError('无法读取 Commit 对象')
    data, offset, sources = process.stdout, 0, {}
    for i, (path, _, _) in enumerate(selected):
        header_end = data.index(b'\n', offset)
        size = int(data[offset:header_end].split()[-1])
        raw = data[header_end + 1:header_end + 1 + size]
        offset = header_end + size + 2
        try:
            text = raw.decode('utf-8')
        except UnicodeDecodeError:
            skipped.append(dict(path=path, reason='invalid_utf8', size_bytes=size))
        else:
            # A literal NUL can be part of otherwise valid source/Markdown.
            # Keep exact UTF-8 bytes and reject only control-heavy binary data.
            controls = sum(byte < 32 and byte not in (9, 10, 13) for byte in raw)
            if raw and controls / len(raw) > 0.05:
                skipped.append(dict(path=path, reason='binary_content', size_bytes=size))
            else:
                sources[path] = text
        if i % 50 == 0:
            stage('SCANNING', i + 1, len(selected))
    return sources, len(inventory)


def analyze(repo, ref, stage, previous=None, options=None):
    options = {**SCAN_OPTIONS, **(options or {})}
    stage('FETCHING')
    commit = git(repo['path'], 'rev-parse', '--verify', '--end-of-options', ref + '^{commit}').decode().strip()
    sid = uid('snap', repo['id'], commit, PARSER_VERSION, json.dumps(options, sort_keys=True))
    stage('SCANNING')
    skipped = []
    sources, total_files = read_blobs(repo['path'], commit, stage, options, skipped)
    if not sources:
        raise ValueError('没有可分析的文本文件')
    stage('PARSING')
    parsed = parse_sources(sources, repo['name'], commit, (previous or {}).get('analysis', {}).get('files'))
    structures = parsed['files']
    parse_errors = [dict(path=f['path'], message=e) for f in structures for e in f['errors']]
    relationships = resolve_relations(structures, sources)
    stage('PARSING', len(structures), len(sources))
    evidence, nodes, edges = {}, {}, {}

    def ev(path, start=1, end=None, method='committed_blob'):
        lines = sources[path].splitlines() or ['']
        start = min(max(1, start), len(lines))
        end = min(max(start, end or min(start + 12, len(lines))), len(lines))
        content_hash = hashlib.sha256('\n'.join(lines[start - 1:end]).encode()).hexdigest()
        eid = uid('ev', sid, path, start, end, method)
        evidence[eid] = Evidence(id=eid, snapshot_id=sid, file_path=path, range=dict(start_line=start, end_line=end), content_hash=content_hash, method=method).model_dump()
        return eid

    def edge(source, target, kind, eids, status='source_verified'):
        if source == target:
            return
        eid = uid('edge', sid, source, target, kind)
        if eid in edges:
            edges[eid]['evidence_ids'] = list(dict.fromkeys(edges[eid]['evidence_ids'] + eids))[:20]
        else:
            edges[eid] = RelationEdge(id=eid, source_id=source, target_id=target, kind=kind, status=status, evidence_ids=eids).model_dump()

    modules = defaultdict(list)
    for path, text in sources.items():
        module = module_for(path)
        modules[module].append(path)
        fid = uid('file', sid, path)
        nodes[fid] = SymbolNode(id=fid, snapshot_id=sid, kind='file', name=PurePosixPath(path).name, file_path=path, range=dict(start_line=1, end_line=max(1, len(text.splitlines()))), parent_id=uid('module', sid, module), summary=f'{EXTENSIONS.get(PurePosixPath(path).suffix, "文本")} 源文件，位于 {module}。源码来自固定 Commit。', evidence_ids=[ev(path)], module=module, language=EXTENSIONS.get(PurePosixPath(path).suffix, '')).model_dump()
    for module, paths in modules.items():
        mid = uid('module', sid, module)
        first = paths[0]
        nodes[mid] = SymbolNode(id=mid, snapshot_id=sid, kind='module', name=module, file_path=first, range=dict(start_line=1, end_line=min(12, max(1, len(sources[first].splitlines())))), summary=f'按目录聚合的模块，包含 {len(paths)} 个已索引文件。展开可查看文件、符号和真实导入关系。', evidence_ids=[ev(p) for p in paths[:4]], module=module, file_count=len(paths)).model_dump()
        for path in paths:
            edge(mid, uid('file', sid, path), 'contains', [ev(path)])
    all_symbol_ids = {}
    for structure in structures:
        path = structure['path']
        symbol_ids = {s['key']: uid('sym', sid, path, s['key']) for s in structure['symbols']}
        all_symbol_ids.update({(path,key):value for key,value in symbol_ids.items()})
        for symbol in structure['symbols']:
            symbol_id = symbol_ids[symbol['key']]
            parent = symbol_ids.get(symbol.get('parent')) or uid('file', sid, path)
            backend = structure.get('parser_backend', {}).get('name', 'understand-anything-tree-sitter')
            method = 'typescript_compiler' if backend == 'typescript-compiler' else 'understand_anything_tree_sitter'
            parser_label = 'TypeScript compiler AST' if method == 'typescript_compiler' else 'Understand-Anything Tree-sitter'
            eid = ev(path, symbol['start_line'], symbol['end_line'], method)
            identity = uid('identity',repo['id'],path,symbol['kind'],symbol['qualified_name'],json.dumps(symbol.get('parameters',[])))
            nodes[symbol_id] = SymbolNode(id=symbol_id, snapshot_id=sid, kind=symbol['kind'], name=symbol['name'], qualified_name=symbol['qualified_name'], symbol_identity=identity, file_path=path, range=dict(start_line=symbol['start_line'], end_line=symbol['end_line']), parent_id=parent, summary=f'{path} 中的 {symbol["kind"]} 定义，来源为 {parser_label}。', evidence_ids=[eid], module=module_for(path), language=structure['language']).model_dump()
            edge(parent, symbol_id, 'contains', [eid])
            nodes[uid('module', sid, module_for(path))]['symbol_count'] += 1
            nodes[uid('file', sid, path)]['symbol_count'] += 1
    for imp in relationships['imports']:
        path,target = imp['source_path'],imp['target_path']
        eid=ev(path,imp['line'],imp['line'],'resolved_import_declaration')
        edge(uid('file',sid,path),uid('file',sid,target),'imports',[eid],imp['status'])
        edge(uid('module',sid,module_for(path)),uid('module',sid,module_for(target)),'imports',[eid],imp['status'])
    for kind in ['calls','inherits']:
        for relation in relationships[kind]:
            source = all_symbol_ids.get((relation['source_path'],relation['source_key']))
            target = all_symbol_ids.get((relation['target_path'],relation['target_key']))
            if source and target:
                eid=ev(relation['source_path'],relation['line'],relation['line'],relation.get('method','inheritance_declaration'))
                edge(source,target,kind,[eid],relation['status'])
    stage('INDEXING', len(sources), len(sources))
    readme = next((p for p in sources if p.lower() == 'readme.md'), next(iter(sources)))
    paragraphs = [line.strip() for line in sources[readme].splitlines() if line.strip() and not re.match(r'^[#<\[!|`*\-]',line.strip())]
    purpose = paragraphs[0][:450] if readme.lower()=='readme.md' and paragraphs else '已建立源码结构索引，项目解释待模型分析。'
    supported = sum(f['status'] not in {'unsupported','file_only'} for f in structures)
    unsupported = Counter(f['language'] for f in structures if f['status']=='unsupported')
    stage('ANALYZING')
    module_nodes = sorted((n for n in nodes.values() if n['kind'] == 'module'), key=lambda n: -n['file_count'])
    overview = f'# {repo["name"]}\n\n{purpose}\n\n## 阅读起点\n\n[打开 README](evidence:{ev(readme, 1, min(60, len(sources[readme].splitlines()) or 1))})\n\n## 仓库组成\n\n' + '\n'.join(f'- **{n["name"]}**：{n["file_count"]} 个文件，{n["symbol_count"]} 个符号。' for n in module_nodes[:15])
    architecture = '# 系统架构\n\n此视图依据目录聚合与源码中的导入声明生成。目录分组提供导航结构，不代表已经证明的业务分层。\n\n' + '\n'.join(f'## {n["name"]}\n\n{n["summary"]}\n\n[查看模块源码](evidence:{n["evidence_ids"][0]})\n' for n in module_nodes[:15])
    mechanisms = '# 核心机制阅读\n\n当前使用静态分析，尚未配置语言模型。下面提供真实实现入口；算法原理、设计动机和外部理论引用待进一步分析。\n\n' + '\n'.join(f'- **{n["name"]}** · `{n["file_path"]}` [阅读定义](evidence:{n["evidence_ids"][0]})' for n in sorted((n for n in nodes.values() if n['kind'] == 'function'), key=lambda n: -(n['range']['end_line'] - n['range']['start_line']))[:18])
    pages = [dict(slug='overview', title='项目概览', markdown=overview, evidence_ids=[ev(readme)]), dict(slug='architecture', title='系统架构', markdown=architecture, evidence_ids=[n['evidence_ids'][0] for n in module_nodes[:15]]), dict(slug='mechanisms', title='核心机制', markdown=mechanisms, evidence_ids=[]), dict(slug='developer-guide', title='开发者指南', markdown='# 开发者指南\n\n1. 从系统图了解目录模块，再双击进入文件层。\n2. 选中定义打开源码，沿导入关系查找依赖。\n3. 在执行流程页查看静态候选；虚线关系尚未证明实际运行目标。\n4. 修改后提交 Git，再创建新分析快照，比较结构差异。\n\n## 分析边界\n\n- 多语言定义使用 Understand-Anything 的 Tree-sitter 解析器。\n- 语法失败和未支持语言保留文件浏览，解析覆盖范围见快照报告。\n- 未执行仓库代码，也未运行测试或采集 Trace。\n- 此快照为结构模式；生成模型与 Embedding 在本地配置后重新分析启用。', evidence_ids=[])]
    stage('VALIDATING')
    for item in evidence.values():
        lines = sources[item['file_path']].splitlines() or ['']
        bounds = item['range']
        assert 1 <= bounds['start_line'] <= bounds['end_line'] <= len(lines)
        assert item['snapshot_id'] == sid
    for item in edges.values():
        assert item['source_id'] in nodes and item['target_id'] in nodes
        assert all(e in evidence for e in item['evidence_ids'])
    warnings = []
    if unsupported:
        warnings.append('仅提供文件索引的语言：' + '、'.join(f'{k} ({v})' for k, v in unsupported.items()))
    skip_labels = {'file_too_large': '超过单文件大小限制', 'file_count_limit': '超过文件数量限制',
                   'binary_content': '二进制内容', 'invalid_utf8': '非 UTF-8 编码'}
    for reason, count in Counter(item['reason'] for item in skipped).items():
        warnings.append(f'{count} 个文件未索引：{skip_labels[reason]}')
    if parse_errors:
        warnings.append(f'{len(parse_errors)} 项解析错误，已保留可用结果')
    for page in pages:
        page['evidence_ids'] = list(dict.fromkeys(re.findall(r'evidence:(ev_[a-z0-9]+)', page['markdown'])))
    return dict(id=sid, repo_id=repo['id'], commit_sha=commit, ref=ref, created_at=now(), parser_version=PARSER_VERSION, graph_revision=uid('graph', sid), purpose=purpose, nodes=list(nodes.values()), edges=list(edges.values()), evidence=evidence, sources=sources, pages=pages, warnings=warnings,
                analysis=dict(files={f['path']:f for f in structures},upstream=parsed['upstream'],stats=parsed['stats'],unresolved_calls=relationships['unresolved_calls']),
                architecture_layers=[dict(layer, evidence_ids=[ev(path) for path in layer['files'][:8]],status='inferred',method='understand_anything_layer_heuristic') for layer in parsed['layers']],
                coverage=dict(total_files=total_files,indexed_files=len(sources),parsed_files=sum(f['status']=='succeeded' for f in structures),supported_files=supported,skipped_files=len(skipped),skipped_details=skipped,parse_errors=parse_errors,unsupported_languages=dict(unsupported),
                              parser_backends=dict(Counter(f.get('parser_backend',{}).get('name','unknown') for f in structures if f['structural'])),
                              fallback_files=[dict(path=f['path'],backend=f['parser_backend'],reason=f['fallback_reason']) for f in structures if f.get('fallback_reason')]),
                languages=dict(Counter(EXTENSIONS.get(PurePosixPath(p).suffix,'Text') for p in sources)),
                manifest=dict(schema_version='0.2.0',snapshot_id=sid,commit_sha=commit,parser_version=PARSER_VERSION,graph_revision=uid('graph',sid),upstream=parsed['upstream'],analysis_options=options,invalid_source_references=0,inferred_edges=sum(e['status']=='inferred' for e in edges.values()),analysis_mode='structural',llm_enabled=False,embedding_enabled=False))

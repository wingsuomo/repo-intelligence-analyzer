"""Snapshot-scoped projections for architecture, flows and source/Wiki links."""
import fnmatch
import hashlib
import re
from collections import Counter, defaultdict, deque

from apps.api.models import SymbolNode, RelationEdge
from .evidence import EvidenceError, add_evidence

EXPLORER_VERSION = 'explorer-0.4.1'


def implementation_paths(snapshot):
    return {n['file_path'] for n in snapshot['nodes'] if n['kind'] == 'file'
            and re.search(r'\.(py|tsx?|jsx?|mjs|cjs|cs|go|rs|java|c|cpp|h|hpp|rb|php|kt|swift|scala|dart)$', n['file_path'])
            and not re.search(r'(^|/)(tests?|__tests__|fixtures|examples?|docs|scripts)(/|$)|(^|/)(test_|conftest\.)|[._](test|spec)\.', n['file_path'], re.I)}


def architecture_context(snapshot):
    """Supply representative source across areas, not only the top RAG hit.

    Groups are navigation hints; only the model names semantic responsibilities.
    Coverage excludes tests/examples/docs and is reported with its denominator.
    """
    paths = implementation_paths(snapshot)
    packages = {p.rsplit('/', 1)[0] if '/' in p else '' for p in snapshot['sources']
                if p.endswith(('/package.json', '.csproj', '/pyproject.toml', '/Cargo.toml', '/go.mod'))}
    groups = defaultdict(list)
    for path in sorted(paths):
        package = max((p for p in packages if path.startswith(p + '/')), key=len, default='')
        relative = path[len(package) + 1:] if package else path
        parts = relative.split('/')[:-1]
        count = 2 if parts and parts[0].lower() in {'src', 'lib', 'api', 'services', 'agents'} else 1
        prefix = '/'.join(filter(None, [package, '/'.join(parts[:count])]))
        groups[prefix].append(path)
    nodes = {n['id']: n for n in snapshot['nodes']}
    degree = Counter()
    for e in snapshot['edges']:
        if e['kind'] in {'imports', 'calls'}:
            degree[nodes[e['source_id']]['file_path']] += 1
            degree[nodes[e['target_id']]['file_path']] += 1
    ranked = sorted(groups, key=lambda key: (-sum(degree[p] for p in groups[key]), -len(groups[key]), key))
    representatives = []
    for key in ranked[:18]:
        representatives.append(max(groups[key], key=lambda p: (degree[p], -len(p))))
    chunks = []
    for path in representatives:
        symbols = [n for n in snapshot['nodes'] if n['file_path'] == path and n['kind'] in {'function', 'class'}]
        symbol = max(symbols, key=lambda n: n['range']['end_line'] - n['range']['start_line'], default=None)
        lines = snapshot['sources'][path].splitlines() or ['']
        start = max(1, symbol['range']['start_line'] - 2) if symbol else 1
        end = min(len(lines), start + 45)
        while end > start and len('\n'.join(lines[start-1:end])) > 1900:
            end -= 1
        eid = add_evidence(snapshot, path, start, end, 'architecture_representative')
        chunks.append(dict(path=path, start_line=start, end_line=end,
                           text='\n'.join(lines[start-1:end]), evidence_id=eid))
    return dict(snapshot_id=snapshot['id'], chunks=chunks, evidence_ids=[c['evidence_id'] for c in chunks],
                characters=sum(len(c['text']) for c in chunks),
                areas=[{'prefix':key, 'implementation_files':len(groups[key]), 'paths':groups[key]} for key in ranked],
                coverage_requirement={'implementation_files':len(paths), 'minimum_fraction':0.6,
                                      'minimum_components':4 if len(paths)>=80 else 1})


def identifier(prefix, *parts):
    return prefix + '_' + hashlib.sha256('\0'.join(map(str, parts)).encode()).hexdigest()[:20]


def all_nodes(snapshot):
    return snapshot['nodes'] + snapshot.get('system_model', {}).get('nodes', [])


def find_node(snapshot, node_id):
    node = next((n for n in all_nodes(snapshot) if n['id'] == node_id), None)
    if node is None:
        raise KeyError('节点不属于当前快照')
    return node


def wiki_catalog(snapshot):
    kinds = {c['slug']: c['kind'] for c in snapshot.get('catalog', {}).get('chapters', [])}
    legacy = {'overview': 'overview', 'architecture': 'architecture', 'mechanisms': 'mechanism',
              'developer-guide': 'guide'}
    return [dict(slug=p['slug'], title=p['title'], kind=p.get('kind') or kinds.get(p['slug']) or legacy.get(p['slug'], 'other'))
            for p in snapshot['pages']]


def build_system_model(value, snapshot, allowed):
    """Validate semantic membership, then aggregate only existing code edges.

    Component responsibility and model-proposed relationships remain inferred.
    Every component must have evidence in its own explicitly assigned files.
    """
    raw = value.get('components')
    if not isinstance(raw, list) or not 1 <= len(raw) <= 16:
        raise EvidenceError('架构须包含 1 至 16 个有源码依据的组件')
    sid = snapshot['id']
    files = {n['file_path']: n for n in snapshot['nodes'] if n['kind'] == 'file'}
    nodes, owners, keys = [], {}, {}
    ownership_conflicts = defaultdict(list)
    reference_errors = []
    types = {'application', 'service', 'library', 'domain', 'database', 'queue', 'integration', 'infrastructure'}
    for item in raw:
        if not isinstance(item, dict):
            raise EvidenceError('架构组件格式无效')
        key = item.get('key', '')
        if not isinstance(key, str) or not re.fullmatch(r'[a-z][a-z0-9-]{0,69}', key) or key in keys:
            raise EvidenceError('组件 key 无效或重复')
        if item.get('kind') not in types:
            raise EvidenceError('未知的架构组件类型')
        if any(not isinstance(item.get(k), str) or not item[k].strip() for k in ('name', 'summary')):
            raise EvidenceError('组件缺少职责或名称')
        paths, patterns = item.get('paths', []), item.get('patterns', [])
        if not isinstance(paths, list) or any(not isinstance(p, str) or p not in files for p in paths):
            raise EvidenceError(f'组件 {key} 包含未知路径：' + str(paths))
        if not isinstance(patterns, list) or any(not isinstance(p, str) or not p or len(p) > 200 for p in patterns):
            raise EvidenceError('组件文件模式无效')
        matched = set(paths)
        for pattern in patterns:
            selected = {p for p in files if fnmatch.fnmatchcase(p, pattern)}
            if not selected:
                raise EvidenceError('文件模式没有匹配当前快照：' + pattern)
            matched.update(selected)
        excluded = item.get('exclude_patterns', [])
        if not isinstance(excluded, list) or any(not isinstance(p, str) or not p or len(p) > 200 for p in excluded):
            raise EvidenceError('组件排除模式无效')
        for pattern in excluded:
            matched.difference_update(p for p in files if fnmatch.fnmatchcase(p, pattern))
        if not matched:
            raise EvidenceError(f'组件 {key} 没有任何源码成员，请核对 paths / patterns / exclude_patterns')
        overlap = matched & owners.keys()
        if overlap:
            for path in sorted(overlap):
                prior_key = next(n['module'] for n in nodes if n['id'] == owners[path])
                ownership_conflicts[(prior_key, key)].append(path)
        refs = item.get('evidence_ids', [])
        if not isinstance(refs, list) or not refs or any(not isinstance(e, str) or e not in allowed or e not in snapshot['evidence'] for e in refs):
            raise EvidenceError(f'组件 {key} 职责必须引用已读取的证据：' + str(refs))
        outside = [f"{e} → {snapshot['evidence'][e]['file_path']}" for e in refs
                   if snapshot['evidence'][e]['file_path'] not in matched]
        if outside:
            reference_errors.append(f'组件 {key} 职责引用必须来自其成员文件；以下证据不属于该组件：'
                                    + ', '.join(outside) + '。请更换为组件成员中的已读证据，或修正成员归属。')
        first = snapshot['evidence'][refs[0]]
        nid = identifier('component', sid, key)
        node = SymbolNode(id=nid, snapshot_id=sid, kind='component', component_type=item['kind'],
                          name=item['name'][:100], summary=item['summary'][:1600],
                          file_path=first['file_path'], range=first['range'], status='inferred',
                          evidence_ids=list(dict.fromkeys(refs)), module=key,
                          member_ids=[files[p]['id'] for p in sorted(matched)], file_count=len(matched),
                          symbol_count=sum(files[p]['symbol_count'] for p in matched)).model_dump()
        nodes.append(node); keys[key] = nid
        owners.update({p: nid for p in matched})
    if ownership_conflicts:
        detail = '; '.join(f'{a} 与 {b}（{len(paths)} 个）: ' + ', '.join(paths[:3])
                           for (a,b), paths in ownership_conflicts.items())
        reference_errors.append('架构组件文件归属重叠：' + detail +
                                '。请一次修复全部冲突；缩小 patterns 或使用 exclude_patterns。* 会匹配子目录。')
    if reference_errors:
        raise EvidenceError('\n'.join(reference_errors))
    implementation = implementation_paths(snapshot)
    assigned_implementation = implementation & owners.keys()
    if len(implementation) >= 20 and len(assigned_implementation) / len(implementation) < .6:
        missing = sorted(implementation - owners.keys())
        raise EvidenceError(f'架构覆盖不足：仅 {len(assigned_implementation)}/{len(implementation)} 个主要实现文件，须覆盖至少 60%。'
                            '请按能力使用 patterns 扩大有依据的组件成员（同一能力无需每文件一个组件）。未覆盖示例：' + ', '.join(missing[:12]))
    if len(implementation) >= 80 and len(nodes) < 4:
        raise EvidenceError('中大型仓库至少需要 4 个有独立职责和源码依据的组件，不能把整个系统收缩为一个代码片段。')
    code_nodes = {n['id']: n for n in snapshot['nodes']}
    groups = {}
    for edge in snapshot['edges']:
        if edge['kind'] not in {'calls', 'imports', 'inherits'}:
            continue
        source, target = code_nodes[edge['source_id']], code_nodes[edge['target_id']]
        if source['kind'] == 'module' or target['kind'] == 'module':
            continue
        a, b = owners.get(source['file_path']), owners.get(target['file_path'])
        if not a or not b or a == b:
            continue
        group = groups.setdefault((a, b), {'evidence': set(), 'edges': [], 'kinds': set()})
        group['evidence'].update(edge['evidence_ids']); group['edges'].append(edge['id']); group['kinds'].add(edge['kind'])
    edges = [RelationEdge(id=identifier('system_edge', sid, a, b), source_id=a, target_id=b,
                         kind='depends_on', status='inferred', evidence_ids=sorted(g['evidence'])[:30],
                         reason='按语义组件归属聚合已有 ' + '/'.join(sorted(g['kinds'])) + ' 关系；不代表运行时通信。',
                         underlying_edge_ids=g['edges']).model_dump() for (a, b), g in sorted(groups.items())]
    # Model-only data/service relationships never become verified call edges.
    for item in value.get('relationships', []):
        if not isinstance(item, dict) or item.get('source') not in keys or item.get('target') not in keys:
            raise EvidenceError('架构关系的端点不存在')
        kind = item.get('kind')
        if kind not in {'reads_from', 'writes_to', 'serves', 'publishes', 'subscribes', 'depends_on'}:
            raise EvidenceError('架构关系类型无效')
        refs = item.get('evidence_ids', [])
        if not isinstance(refs, list) or not refs or any(not isinstance(e, str) or e not in allowed for e in refs):
            raise EvidenceError('架构关系缺少已读取证据')
        a, b = keys[item['source']], keys[item['target']]
        if a == b:
            raise EvidenceError('架构关系不能连接自身')
        if not isinstance(item.get('reason'), str) or not item['reason'].strip():
            raise EvidenceError('架构关系缺少推断说明')
        # Do not duplicate an existing aggregate dependency.
        if any(e['source_id'] == a and e['target_id'] == b and e['kind'] == kind for e in edges):
            continue
        edges.append(RelationEdge(id=identifier('semantic_edge', sid, a, b, kind), source_id=a, target_id=b,
                                  kind=kind, status='inferred', evidence_ids=refs, reason=item['reason'][:1000]).model_dump())
    return dict(version=EXPLORER_VERSION, snapshot_id=sid, nodes=nodes, edges=edges,
                membership=owners, coverage={'assigned_files': len(owners), 'indexed_files': len(files),
                                            'implementation_files':len(implementation),
                                            'assigned_implementation_files':len(assigned_implementation),
                                            'unassigned_implementation_files':sorted(implementation - owners.keys()),
                                            'unassigned_files': sorted(files.keys() - owners.keys())},
                limitations=[str(x)[:500] for x in value.get('limitations', [])[:8]])


def entrypoints(snapshot, query='', component_id='', cursor=0, limit=40):
    members = None
    if component_id:
        component = find_node(snapshot, component_id)
        members = set(component.get('member_ids', []))
    file_ids = {n['file_path']: n['id'] for n in snapshot['nodes'] if n['kind'] == 'file'}
    incoming = Counter(e['target_id'] for e in snapshot['edges'] if e['kind'] == 'calls')
    outgoing = Counter(e['source_id'] for e in snapshot['edges'] if e['kind'] == 'calls')
    found = []
    for node in snapshot['nodes']:
        if node['kind'] != 'function' or (members is not None and file_ids[node['file_path']] not in members):
            continue
        if query and query.casefold() not in (node['name'] + ' ' + node['qualified_name'] + ' ' + node['file_path']).casefold():
            continue
        lines = snapshot['sources'][node['file_path']].splitlines()
        start = node['range']['start_line']
        prefix = '\n'.join(lines[max(0, start - 6):start])
        name = node['name']
        kind, reason = 'function', '可从此函数查看静态调用候选；入口角色未证明。'
        if re.search(r'@\w+(?:\.\w+)*\.(?:get|post|put|delete|patch|route)\s*\(|\[Http(?:Get|Post|Put|Delete|Patch)', prefix):
            kind, reason = 'http', '相邻声明中存在 HTTP 路由标记；请求绑定仍需核对源码。'
        elif name.lower() in {'main', 'cli', '__main__'}:
            kind, reason = 'cli', '函数名称符合命令行入口约定。'
        elif re.search(r'^(on[A-Z_]|handle|consume)', name):
            kind, reason = 'event', '名称符合处理器约定；事件绑定尚未证明。'
        elif re.search(r'^(run|execute|generate|process|analyze|build|prepare)', name, re.I):
            kind, reason = 'pipeline', '名称符合处理流程约定。'
        test = bool(re.search(r'(^|/)(tests?|__tests__)(/|$)|\.test\.|test_', node['file_path']))
        rank = (test, kind == 'function', incoming[node['id']] > 0, -outgoing[node['id']], node['file_path'], start)
        found.append((rank, dict(node_id=node['id'], name=node['qualified_name'] or name, file_path=node['file_path'],
                                 kind=kind, reason=reason, status='inferred', evidence_ids=node['evidence_ids'])))
    found.sort(key=lambda row: row[0])
    return dict(snapshot_id=snapshot['id'], items=[v for _, v in found[cursor:cursor + limit]], total=len(found),
                next_cursor=cursor + limit if cursor + limit < len(found) else None)


def trace_flow(snapshot, entry_node_id, max_depth=4, node_limit=60):
    entry = find_node(snapshot, entry_node_id)
    if entry['kind'] != 'function':
        raise ValueError('请选择一个函数作为追踪入口')
    nodes = {n['id']: n for n in snapshot['nodes']}
    outgoing = defaultdict(list)
    for edge in snapshot['edges']:
        if edge['kind'] == 'calls':
            outgoing[edge['source_id']].append(edge)
    for edges in outgoing.values():
        edges.sort(key=lambda e: (min(snapshot['evidence'][i]['range']['start_line'] for i in e['evidence_ids']), e['id']))
    depths = {entry_node_id: 0}; queue = deque([entry_node_id]); chosen = {}; boundaries = []
    while queue:
        current = queue.popleft()
        if depths[current] >= max_depth:
            if outgoing[current]:
                boundaries.append(dict(node_id=current, reason='depth_limit', detail='达到深度上限，后续调用未展开。'))
            continue
        for edge in outgoing[current]:
            target = edge['target_id']
            if target not in depths:
                if len(depths) >= node_limit:
                    boundaries.append(dict(node_id=current, reason='node_limit', detail='达到节点预算，部分调用未展开。'))
                    continue
                depths[target] = depths[current] + 1; queue.append(target)
            chosen[edge['id']] = edge
    unresolved = snapshot.get('analysis', {}).get('unresolved_calls', [])
    for nid in depths:
        node = nodes[nid]
        missing = [c for c in unresolved if c.get('path', c.get('source_path')) == node['file_path']
                   and node['range']['start_line'] <= c.get('line', 0) <= node['range']['end_line']]
        if missing:
            names = list(dict.fromkeys(str(c.get('callee', '?')) for c in missing))
            boundaries.append(dict(node_id=nid, reason='unresolved_call', detail='未解析目标：' + '、'.join(names[:8])))
    unique = {(b['node_id'], b['reason']): b for b in boundaries}
    return dict(id=identifier('trace', snapshot['id'], entry_node_id, max_depth, node_limit),
                snapshot_id=snapshot['id'], commit_sha=snapshot['commit_sha'], graph_revision=snapshot['graph_revision'],
                name=entry['qualified_name'] or entry['name'], entry=entry, flow_kind='static_candidate', status='inferred',
                description='从指定入口沿已有调用候选展开。多条出边表示多个调用目标，不证明分支条件或执行先后。',
                nodes=[nodes[n] for n in depths], edges=list(chosen.values()),
                steps=[dict(source=nodes[e['source_id']], target=nodes[e['target_id']], edge=e, depth=depths[e['source_id']]) for e in chosen.values()],
                truncated=any(b['reason'] in {'depth_limit', 'node_limit'} for b in boundaries), boundaries=list(unique.values()),
                limitations=['调用目标仍受静态解析能力限制；未执行仓库代码，未采集运行时轨迹。'],
                max_depth=max_depth, node_limit=node_limit)


def _overlaps(a, b):
    return a['file_path'] == b['file_path'] and a['range']['start_line'] <= b['range']['end_line'] and b['range']['start_line'] <= a['range']['end_line']


def related_resources(snapshot, node_id='', evidence_id='', slug='', cursor=0, limit=40):
    """Both directions use exactly the same range intersections, never names."""
    node = find_node(snapshot, node_id) if node_id else None
    evidence = snapshot['evidence']
    if evidence_id and evidence_id not in evidence:
        raise KeyError('证据不属于当前快照')
    catalog = {p['slug']: p for p in wiki_catalog(snapshot)}
    page = next((p for p in snapshot['pages'] if p['slug'] == slug), None) if slug else None
    if slug and not page:
        raise KeyError('章节不属于当前快照')
    nodes = all_nodes(snapshot)
    file_paths = {n['id']: n['file_path'] for n in snapshot['nodes'] if n['kind'] == 'file'}

    def matches(n, ev):
        if n['kind'] == 'component':
            return ev['file_path'] in {file_paths[i] for i in n['member_ids'] if i in file_paths}
        return _overlaps(n, ev)

    if page:
        refs = [evidence[e] for e in page['evidence_ids'] if e in evidence]
    elif evidence_id:
        refs = [evidence[evidence_id]]
    elif node:
        refs = [evidence[e] for e in node['evidence_ids'] if e in evidence]
    else:
        raise ValueError('请选择节点、证据或章节')
    related_nodes = [n for n in nodes if any(matches(n, ev) for ev in refs)]
    related_nodes.sort(key=lambda n: ({'function': 0, 'class': 1, 'component': 2, 'file': 3, 'module': 4}.get(n['kind'], 5),
                                     n['file_path'], n['range']['start_line'], n['id']))
    pages = []
    for candidate in snapshot['pages']:
        ids = [e for e in candidate['evidence_ids'] if e in evidence and
               (matches(node, evidence[e]) if node else any(_overlaps(evidence[e], ev) for ev in refs))]
        if ids:
            pages.append({**catalog[candidate['slug']], 'evidence_ids': ids,
                          'reason': '章节引用组件成员源码' if node and node['kind'] == 'component' else '章节引用与源码范围相交'})
    return dict(snapshot_id=snapshot['id'], nodes=related_nodes[cursor:cursor + limit], pages=pages,
                total_nodes=len(related_nodes), next_cursor=cursor + limit if cursor + limit < len(related_nodes) else None)


def graph_projection(snapshot, view='system', level=1, focus_node_id=None, q='', statuses='', edge_types='', cursor=0, limit=60):
    focus = find_node(snapshot, focus_node_id) if focus_node_id else None
    system = snapshot.get('system_model')
    warnings = list(snapshot['warnings'])
    edges = snapshot['edges']
    if view == 'system' and level <= 1 and system:
        candidates, edges = system['nodes'], system['edges']
        unassigned = len(system['coverage']['unassigned_files'])
        if unassigned:
            warnings.append(f'{unassigned} 个文件尚未归入语义组件，可在代码视图查看。')
    elif level <= 1:
        candidates = [n for n in snapshot['nodes'] if n['kind'] == 'module']
        if view == 'system':
            warnings.append('此历史快照没有语义架构，显示目录分组；重新分析可生成语义组件。')
    elif level == 2:
        candidates = [n for n in snapshot['nodes'] if n['kind'] == 'file' and
                      (not focus or (n['id'] in focus['member_ids'] if focus.get('member_ids') else n['module'] == focus['module']))]
    else:
        candidates = [n for n in snapshot['nodes'] if n['kind'] in {'function', 'class'} and
                      (not focus or n['file_path'] == focus['file_path'])]
    if q:
        candidates = [n for n in candidates if q.casefold() in (n['name'] + ' ' + n['file_path'] + ' ' + n['summary']).casefold()]
    # A source/Wiki deep link must show its target even in files with hundreds
    # of symbols. Keep the focused file/symbol first, then paginate consistently.
    candidates = sorted(candidates, key=lambda n: (n['id'] != focus_node_id, n['name'], n['id']))
    found = candidates[cursor:cursor + limit]; ids = {n['id'] for n in found}
    edges = [e for e in edges if e['source_id'] in ids and e['target_id'] in ids
             and (not statuses or e['status'] in statuses.split(',')) and (not edge_types or e['kind'] in edge_types.split(','))]
    return dict(snapshot_id=snapshot['id'], commit_sha=snapshot['commit_sha'], graph_revision=snapshot['graph_revision'],
                view=view, level=level, nodes=found, edges=edges, total_nodes=len(candidates), truncated=len(found) < len(candidates),
                next_cursor=cursor + limit if cursor + limit < len(candidates) else None, warnings=warnings)

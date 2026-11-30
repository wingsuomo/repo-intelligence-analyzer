"""Compare committed code separately from changes in analysis capability."""
import hashlib

from apps.api.analyzer import git
from .workflow import incremental_plan


def tree_objects(path, commit):
    objects = {}
    for entry in git(path, 'ls-tree', '-r', '-z', commit).split(b'\0'):
        if entry:
            meta, filename = entry.split(b'\t', 1)
            mode, kind, oid = meta.decode().split()
            if kind == 'blob':
                objects[filename.decode('utf-8', errors='replace')] = (mode, oid)
    return objects


def compare_snapshots(a, b, repo_path):
    reasons = []
    for key in ('parser_version',):
        if a.get(key) != b.get(key):
            reasons.append(key)
    if a['manifest'].get('schema_version') != b['manifest'].get('schema_version'):
        reasons.append('schema_version')
    policies = lambda s: {k: v for k, v in s['manifest'].get('analysis_options', {}).items()
                         if k != 'intelligence_configuration'}
    if policies(a) != policies(b):
        reasons.append('analysis_scope')
    old_sources, new_sources = a['sources'], b['sources']
    warnings = []
    paths = old_sources.keys() | new_sources.keys()
    files = []
    basis = 'git_objects'
    if a['commit_sha'] != b['commit_sha']:
        try:
            old_tree, new_tree = tree_objects(repo_path, a['commit_sha']), tree_objects(repo_path, b['commit_sha'])
            for path in sorted(paths):
                before, after = old_tree.get(path), new_tree.get(path)
                if before != after:
                    files.append(dict(path=path, change='added' if before is None else 'removed' if after is None else 'modified'))
            if any(old_tree.get(p) == new_tree.get(p) for p in old_sources.keys() ^ new_sources.keys()):
                reasons.append('indexed_coverage')
        except (ValueError, OSError):
            basis = 'indexed_common_files'
            files = [dict(path=p, change='modified') for p in sorted(old_sources.keys() & new_sources.keys())
                     if old_sources[p] != new_sources[p]]
            reasons.append('git_objects_unavailable')
            warnings.append('Git 对象不可用，仅比较两边均已索引的文件；不推断新增或删除。')
    elif old_sources.keys() != new_sources.keys():
        reasons.append('indexed_coverage')
    old = {n['symbol_identity']: n for n in a['nodes'] if n.get('symbol_identity')}
    new = {n['symbol_identity']: n for n in b['nodes'] if n.get('symbol_identity')}
    compatible = not reasons and bool(old and new)

    def body(s, node):
        r = node['range']
        text = '\n'.join(s['sources'][node['file_path']].splitlines()[r['start_line'] - 1:r['end_line']])
        return hashlib.sha256(text.encode()).hexdigest()

    modified = [dict(before=old[k], after=new[k]) for k in sorted(old.keys() & new.keys())
                if compatible and body(a, old[k]) != body(b, new[k])]
    if reasons:
        warnings.append('分析配置或覆盖不一致，符号与依赖比较已降级；下方代码变化来自固定 Commit，分析变化另列。')
    warnings.append('静态依赖影响不等同于运行时影响范围。')
    return dict(from_snapshot=a['id'], to_snapshot=b['id'], same_commit=a['commit_sha'] == b['commit_sha'],
                comparison_compatibility='symbol_identity' if compatible else 'file_level',
                compatibility_reasons=reasons, comparison_basis=basis, changes=files,
                summary={kind: sum(f['change'] == kind for f in files) for kind in ('added', 'removed', 'modified')},
                symbols=dict(added=[new[k] for k in sorted(new.keys() - old.keys())] if compatible else [],
                             removed=[old[k] for k in sorted(old.keys() - new.keys())] if compatible else [],
                             modified=modified, stable=len(old.keys() & new.keys()) if compatible else None),
                analysis_changes=dict(parser_from=a['parser_version'], parser_to=b['parser_version'],
                                      indexed_added=sorted(new_sources.keys() - old_sources.keys()),
                                      indexed_removed=sorted(old_sources.keys() - new_sources.keys()),
                                      detected_symbols_added=len(new.keys() - old.keys()),
                                      detected_symbols_removed=len(old.keys() - new.keys())),
                impact=incremental_plan(b, a) if compatible and b.get('analysis') else None, warnings=warnings)

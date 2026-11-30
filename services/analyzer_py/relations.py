"""Resolve explicit imports and scoped call candidates over a whole snapshot.

Import declarations and inheritance declarations have source evidence. Calls
remain candidates: a static binding cannot prove actual runtime dispatch.
"""
import os
import re
from collections import defaultdict
from pathlib import PurePosixPath


def resolve_relations(files, sources):
    by_path = {f['path']: f for f in files}
    by_name = defaultdict(list)
    for file in files:
        for symbol in file['symbols']:
            by_name[(file['path'], symbol['name'])].append(symbol)
    imports, calls, inheritance, unresolved = [], [], [], []
    bindings = defaultdict(list)

    def existing(base, suffixes):
        base = os.path.normpath(base).replace(os.sep, '/')
        return next((base+suffix for suffix in suffixes if base+suffix in sources), None)

    def targets(file, imp):
        path, target = file['path'], imp['target']
        if imp.get('resolved_path') in sources:
            return [imp['resolved_path']]
        if file['language_id'] == 'python':
            depth = len(target)-len(target.lstrip('.'))
            parent = PurePosixPath(path).parent
            for _ in range(max(0, depth-1)):
                parent = parent.parent
            base = str(parent / target.lstrip('.').replace('.', '/')) if depth else target.replace('.', '/')
            resolved = existing(base, ['.py', '/__init__.py', '.pyi'])
            return [resolved] if resolved else []
        if target.startswith('.'):
            base = str(PurePosixPath(path).parent / target)
            resolved = existing(base, ['', '.ts', '.tsx', '.js', '.jsx', '/index.ts', '/index.tsx', '/index.js'])
            return [resolved] if resolved else []
        if file['language_id'] in {'csharp', 'java'}:
            namespace = re.sub(r'^(using|import)\s+', '', target).rstrip(';').removesuffix('.*')
            return [p for p, other in by_path.items() if p != path and
                    (namespace in other.get('namespaces', []) or
                     any(namespace == ns+'.'+s['name'] for ns in other.get('namespaces', []) for s in other['symbols'] if s['kind']=='class'))]
        return []

    for file in files:
        path = file['path']
        for imp in file['imports']:
            resolved = targets(file, imp)
            for target in resolved:
                imports.append({'source_path': path, 'target_path': target, 'line': imp['line'],
                                'status': 'source_verified' if len(resolved)==1 else 'inferred'})
                for binding in imp.get('bindings', []):
                    bindings[path].append({**binding, 'target_path': target, 'line': imp['line']})
            # from package import submodule: the binding may designate a module.
            if file['language_id'] == 'python':
                for binding in imp.get('bindings', []):
                    depth = len(imp['target'])-len(imp['target'].lstrip('.'))
                    parent = PurePosixPath(path).parent
                    for _ in range(max(0, depth-1)):
                        parent = parent.parent
                    base = str(parent / imp['target'].lstrip('.').replace('.', '/')) if depth else imp['target'].replace('.', '/')
                    target = existing(base+'/'+binding['name'], ['.py', '/__init__.py'])
                    if target:
                        bindings[path].append({**binding,'name':'*','namespace':True,'target_path':target,'line':imp['line']})
                        imports.append({'source_path':path,'target_path':target,'line':imp['line'],'status':'source_verified'})

    def exported(path, name, seen=None):
        seen = set() if seen is None else seen
        if (path, name) in seen or len(seen)>12:
            return []
        seen.add((path, name))
        result = [(path,s) for s in by_name[(path,name)] if not s.get('owner')]
        if name == 'default':
            defaults = {e['name'] for e in by_path.get(path,{}).get('exports',[]) if e.get('isDefault')}
            result = [(path,s) for s in by_path.get(path,{}).get('symbols',[]) if s['name'] in defaults]
        if not result:
            for binding in bindings[path]:
                if binding['alias'] == name and not binding.get('namespace'):
                    result.extend(exported(binding['target_path'], binding['name'], seen.copy()))
        return result

    def candidates(file, caller, target):
        path = file['path']
        parts = target.replace('::','.').split('.')
        head, leaf = parts[0], parts[-1]
        if head not in {'self','this','cls'} and any(re.search(r'\b'+re.escape(head)+r'\b', p) for p in caller.get('parameters', [])):
            return []  # A parameter shadows a module/function binding.
        local = []
        if len(parts)==1:
            owner = caller.get('owner','')
            allowed = {owner, caller.get('qualified_name',''), ''}
            if file['language_id'] in {'python','typescript','javascript'}:
                # A class namespace is not a method's lexical scope: foo() is
                # different from self.foo()/this.foo(). Nested functions are.
                classes = {s['qualified_name'] for s in file['symbols'] if s['kind']=='class'}
                allowed -= classes
            local = [(path,s) for s in by_name[(path,leaf)] if s.get('owner','') in allowed]
            scoped = [pair for pair in local if pair[1].get('owner') == owner]
            if scoped: local = scoped
        elif head in {'self','this','cls'}:
            local = [(path,s) for s in by_name[(path,leaf)] if s.get('owner') == caller.get('owner')]
        else:
            local = [(path,s) for s in by_name[(path,leaf)] if s.get('qualified_name') == target]
        if local:
            return local
        result = []
        for binding in bindings[path]:
            if binding.get('type_only'):
                continue
            if binding['alias'] != head:
                continue
            if binding.get('namespace') and len(parts)>1:
                result.extend(exported(binding['target_path'], '.'.join(parts[1:])))
            elif len(parts)==1:
                result.extend(exported(binding['target_path'], binding['name']))
            else:
                qualified=binding['name']+'.'+'.'.join(parts[1:])
                result.extend((binding['target_path'],s) for s in by_name[(binding['target_path'],leaf)] if s['qualified_name']==qualified)
        if not result and file['language_id'] in {'csharp','java','go'}:
            imported_paths={i['target_path'] for i in imports if i['source_path']==path}
            for other_path, other in by_path.items():
                same_package = bool(set(file.get('namespaces',[])) & set(other.get('namespaces',[])))
                if other_path not in imported_paths and not (same_package and PurePosixPath(other_path).parent==PurePosixPath(path).parent):
                    continue
                result.extend((other_path,s) for s in by_name[(other_path,leaf)] if
                              (len(parts)>1 and s['qualified_name'].endswith('.'.join(parts))) or
                              (len(parts)==1 and not s.get('owner')))
        unique={(p,s['key']):(p,s) for p,s in result}
        return list(unique.values())

    for file in files:
        symbols = {s['key']:s for s in file['symbols']}
        for call in file['calls']:
            caller = symbols.get(call['caller'])
            found = candidates(file, caller, call['callee']) if caller else []
            if len(found)==1:
                target_path, target = found[0]
                calls.append({'source_path':file['path'],'source_key':call['caller'],
                              'target_path':target_path,'target_key':target['key'],
                              'line':call['line'],'status':'inferred',
                              'method':'scoped_import_binding_candidate' if target_path!=file['path'] else 'scoped_local_candidate'})
            else:
                unresolved.append({'path':file['path'],**call,'reason':'ambiguous' if found else 'external_or_unresolved'})
        for base in file.get('inheritance',[]):
            found = candidates(file, {'owner':'','parameters':[]}, base['target'])
            if len(found)==1 and found[0][1]['kind']=='class':
                inheritance.append({'source_path':file['path'],'source_key':base['source'],
                                    'target_path':found[0][0],'target_key':found[0][1]['key'],
                                    'line':base['line'],'status':'source_verified'})
    return {'imports':imports,'calls':calls,'inherits':inheritance,'unresolved_calls':unresolved}

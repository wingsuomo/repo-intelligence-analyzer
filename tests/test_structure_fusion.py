import json
import subprocess

from apps.api.analyzer import analyze
from services.analyzer_py.structure import parse_sources
from services.analyzer_py.relations import resolve_relations


def test_real_upstream_parser_covers_languages_and_exact_method_ranges():
    sources = {
        'a.py': 'class A:\n    def run(self, value):\n        return value\n',
        'a.ts': 'export class A {\n run(value: string) { return value; }\n}\n',
        'a.js': 'export function run(value) { return value; }\n',
        'a.cs': 'class A {\n public string Run(string value) { return value; }\n}\n',
        'a.go': 'package app\nfunc run(value string) string { return value }\n',
        'a.rs': 'fn run(value: &str) -> String { value.to_string() }\n',
        'A.java': 'class A {\n String run(String value) { return value; }\n}\n',
    }
    result = parse_sources(sources, 'polyglot', 'fixture')
    assert result['upstream']['commit'] == '17550efd7f70c9af683ce2b4bf0bd71f42593500'
    assert all(f['status']=='succeeded' for f in result['files'])
    for file in result['files']:
        method = next(s for s in file['symbols'] if s['name'].lower()=='run')
        lines=sources[file['path']].splitlines()
        assert 1 <= method['start_line'] <= method['end_line'] <= len(lines)
        assert 'run' in '\n'.join(lines[method['start_line']-1:method['end_line']]).lower()
    assert next(f for f in result['files'] if f['path']=='a.py')['symbols'][1]['qualified_name']=='A.run'


def test_aliases_reexports_and_cross_file_candidates_are_resolved_without_global_name_guessing():
    sources = {
        'api/entry.py':'from api.worker import clean as normalize\n\ndef run(value):\n    return normalize(value)\n',
        'api/worker.py':'def clean(value):\n    return value.strip()\n',
        'other.py':'def normalize(value):\n    return "unrelated"\n',
        'shadow.py':'from api.worker import clean\ndef run(clean):\n    return clean()\n',
        'src/main.ts':'import { clean as normalize } from "@/index";\nexport function run(v:string) { return normalize(v); }\n',
        'src/index.ts':'export { clean } from "./worker";\n',
        'src/worker.ts':'export function clean(v:string) { return v.trim(); }\n',
        'tsconfig.json':json.dumps({'compilerOptions':{'baseUrl':'.','paths':{'@/*':['src/*']}}}),
    }
    parsed=parse_sources(sources,'aliases','fixture')
    relations=resolve_relations(parsed['files'],sources)
    pairs={(r['source_path'],r['target_path']) for r in relations['calls']}
    assert ('api/entry.py','api/worker.py') in pairs
    assert ('src/main.ts','src/worker.ts') in pairs
    assert not any(source=='shadow.py' or target=='other.py' for source,target in pairs)
    assert all(r['status']=='inferred' for r in relations['calls'])


def test_syntax_failure_is_explicit_and_never_a_successful_empty_parse():
    parsed=parse_sources({'broken.py':'def run(:\n return 2\n'},'broken','fixture')
    file=parsed['files'][0]
    assert file['status']=='failed'
    assert file['errors'] and not file['symbols']
    assert file['fingerprint']['hasStructuralAnalysis'] is False


def test_class_methods_are_not_implicit_lexical_functions_and_go_receivers_are_distinct():
    sources={
        'scope.py':'class A:\n    def target(self):\n        return 1\n    def run(self):\n        target()\n        self.target()\n',
        'receivers.go':'package app\ntype A struct {}\ntype B struct {}\nfunc (a *A) Run() {}\nfunc (b *B) Run() {}\n',
    }
    parsed=parse_sources(sources,'scopes','fixture')
    calls=resolve_relations(parsed['files'],sources)['calls']
    assert [c['line'] for c in calls if c['source_path']=='scope.py']==[6]
    methods=[s for f in parsed['files'] if f['path']=='receivers.go' for s in f['symbols'] if s['name']=='Run']
    assert {m['qualified_name'] for m in methods}=={'A.Run','B.Run'}


def test_upstream_fingerprint_and_cache_distinguish_body_and_signature_changes():
    sources={'entry.py':'def run(value):\n    return value\n','stable.py':'def stable():\n    return 1\n'}
    first=parse_sources(sources,'incremental','v1')
    previous={f['path']:f for f in first['files']}
    sources['entry.py']='def run(value):\n    return value.strip()\n'
    body=parse_sources(sources,'incremental','v2',previous)
    assert body['stats']=={'parsed_files':1,'reused_files':1}
    assert next(f for f in body['files'] if f['path']=='entry.py')['change_level']=='COSMETIC'
    sources['entry.py']='def run(value, mode):\n    return value\n'
    signature=parse_sources(sources,'incremental','v3',previous)
    assert next(f for f in signature['files'] if f['path']=='entry.py')['change_level']=='STRUCTURAL'


def test_snapshot_contains_upstream_provenance_and_stable_cross_version_identity(tmp_path):
    def git(*args):
        return subprocess.check_output(['git','-C',str(tmp_path),*args]).decode().strip()
    git('init','-q')
    (tmp_path/'README.md').write_text('# Fixture\n\nA real integration fixture.\n')
    (tmp_path/'main.py').write_text('from helper import clean\n\ndef run(value):\n    return clean(value)\n')
    (tmp_path/'helper.py').write_text('def clean(value):\n    return value.strip()\n')
    git('add','.')
    git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','First')
    repo={'id':'fixture','name':'not-a-hardcoded-sample','path':str(tmp_path)}
    first=analyze(repo,'HEAD',lambda *a:None)
    before=next(n for n in first['nodes'] if n['name']=='run')
    assert first['purpose']=='A real integration fixture.'
    (tmp_path/'main.py').write_text('# added line\nfrom helper import clean\n\ndef run(value):\n    return clean(value)\n')
    git('add','main.py')
    git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','Move function')
    second=analyze(repo,'HEAD',lambda *a:None,previous=first)
    after=next(n for n in second['nodes'] if n['name']=='run')
    assert first['id'] != second['id']
    assert before['id'] != after['id']
    assert before['symbol_identity']==after['symbol_identity']
    assert second['analysis']['stats']['reused_files']==2
    assert second['manifest']['upstream']['name']=='Understand-Anything'
    assert any(e['kind']=='calls' and e['source_id']==after['id'] for e in second['edges'])

"""Regressions from the six files omitted by the first upstream validation."""
import hashlib
import subprocess

import pytest

from apps.api.analyzer import analyze, read_blobs
from services.analyzer_py.structure import parse_sources
from services.analyzer_py.relations import resolve_relations


@pytest.mark.parametrize(('path', 'source', 'name'), [
    ('attribute.tsx', 'export function View() {\n return <link href="a&b" />;\n}\n', 'View'),
    ('generic.ts', 'export async function run() {\n return load<typeof import("module")>("module",);\n}\n', 'run'),
    ('import-type.tsx', 'interface Props { value: import("./types").Item[]; }\nexport function View(props: Props) { return props.value; }\n', 'View'),
    ('interpolation.cs', 'class C {\n string Render() => $"{x["a"]}{F(x["b"])} {{{x["c"]}";\n}\n', 'Render'),
])
def test_valid_upstream_syntax_preserves_definitions_and_ranges(path, source, name):
    result = parse_sources({path: source}, 'syntax-regression', 'fixture')['files'][0]
    assert result['status'] == 'succeeded', result['errors']
    assert not result['errors']
    symbol = next(s for s in result['symbols'] if s['name'] == name)
    assert name in '\n'.join(source.splitlines()[symbol['start_line']-1:symbol['end_line']])
    assert result['fingerprint']['hasStructuralAnalysis']


@pytest.mark.parametrize(('path', 'source'), [
    ('broken.tsx', 'export function View( { return <link href="a&b" />; }'),
    ('broken.cs', 'class C { string Render( => $"{{{x["a"]}"; }'),
])
def test_parser_recovery_still_rejects_invalid_source(path, source):
    result = parse_sources({path: source}, 'syntax-regression', 'fixture')['files'][0]
    assert result['status'] == 'failed'
    assert result['errors'] and not result['symbols']


def test_compiler_fallback_preserves_import_bindings_and_callback_scopes():
    sources = {
        'main.tsx': '''import { clean as normalize } from './worker';
import type { clean as ghost } from './worker';
export function run(value: string) {
 const element = <a href="a&b" />;
 return normalize(value);
}
export function shadow(normalize: Function) { return normalize('x'); }
export function callbacks() {
 consume((normalize: Function) => normalize('x'));
 ghost('x');
 return normalize('y');
}
''',
        'worker.ts': 'export function clean(value: string) { return value.trim(); }\n',
    }
    parsed = parse_sources(sources, 'fallback-bindings', 'fixture')
    main = next(f for f in parsed['files'] if f['path'] == 'main.tsx')
    assert main['parser_backend']['name'] == 'typescript-compiler'
    assert main['fallback_reason'] == 'tree_sitter_syntax_gap'
    calls = resolve_relations(parsed['files'], sources)['calls']
    assert {(c['source_path'], c['target_path'], c['line']) for c in calls} == {
        ('main.tsx', 'worker.ts', 5), ('main.tsx', 'worker.ts', 11),
    }
    assert {e['name'] for e in main['exports']} == {'run', 'shadow', 'callbacks'}


def commit_fixture(path, files):
    subprocess.run(['git', 'init', '-q', str(path)], check=True)
    for name, content in files.items():
        (path / name).write_bytes(content)
    subprocess.run(['git', '-C', str(path), 'add', '.'], check=True)
    subprocess.run(['git', '-C', str(path), '-c', 'user.name=Fixture',
                    '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'Fixture'], check=True)


def test_utf8_nul_text_is_indexed_exactly_and_parsed_past_the_nul(tmp_path):
    source = 'export function key() { return `a\0b`; }\nexport function after() { return key(); }\n'
    files = {'nul.ts': source.encode(), 'nul.md': b'# Plan\nUse `a\0b` as the delimiter.\n'}
    commit_fixture(tmp_path, files)
    sources, total = read_blobs(tmp_path, 'HEAD', lambda *args: None)
    assert total == len(sources) == 2
    assert {p: text.encode() for p, text in sources.items()} == files
    snapshot = analyze({'id': 'fixture', 'name': 'nul-text', 'path': str(tmp_path)}, 'HEAD', lambda *args: None)
    assert snapshot['coverage']['skipped_files'] == 0
    assert not snapshot['coverage']['parse_errors']
    symbols = {n['name']: n for n in snapshot['nodes'] if n['kind'] == 'function'}
    assert {'key', 'after'} <= symbols.keys()
    evidence = snapshot['evidence'][symbols['key']['evidence_ids'][0]]
    assert evidence['content_hash'] == hashlib.sha256(source.splitlines()[0].encode()).hexdigest()


def test_skipped_inventory_distinguishes_size_count_binary_and_encoding(tmp_path):
    commit_fixture(tmp_path, {
        'a-binary.ts': b'\x00\x01\x02\x03' * 10,
        'b-encoding.md': b'\xff\xfeinvalid',
        'c-large.md': b'a' * 101,
        'd-good.py': b'def run():\n return 1\n',
        'e-limit.py': b'def other():\n return 2\n',
    })
    snapshot = analyze({'id': 'fixture', 'name': 'skip-reasons', 'path': str(tmp_path)},
                       'HEAD', lambda *args: None, options={'max_file_bytes': 100, 'max_files': 3})
    reasons = {item['path']: item['reason'] for item in snapshot['coverage']['skipped_details']}
    assert reasons == {'a-binary.ts': 'binary_content', 'b-encoding.md': 'invalid_utf8',
                       'c-large.md': 'file_too_large', 'e-limit.py': 'file_count_limit'}
    assert snapshot['coverage']['skipped_files'] == 4
    assert snapshot['sources'] == {'d-good.py': 'def run():\n return 1\n'}

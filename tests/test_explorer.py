"""User-facing graph → entry → trace → source ↔ Wiki contracts."""
from copy import deepcopy

import pytest

from test_contract import fixture, git
from apps.api import main
from apps.api.analyzer import analyze
from services.intelligence.evidence import EvidenceError, validate_snapshot
from services.intelligence.explorer import build_system_model, architecture_context


@pytest.fixture
def enriched(fixture):
    client, repo, _, path = fixture
    (path / 'helper.py').write_text('def normalize(value):\n    return trim(value)\n\ndef trim(value):\n    return value.strip()\n')
    git(path, 'add', 'helper.py')
    git(path, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'Trace fixture')
    snap = analyze(repo, 'HEAD', lambda *args: None)
    symbols = {n['name']: n for n in snap['nodes'] if n['kind'] == 'function'}
    raw = {'components': [
        {'key': 'input-orchestration', 'kind': 'service', 'name': '输入处理编排', 'summary': '组合输入准备与规范化。',
         'paths': ['main.py'], 'evidence_ids': symbols['run']['evidence_ids']},
        {'key': 'normalization', 'kind': 'library', 'name': '文本规范化', 'summary': '移除输入两端空白。',
         'paths': ['helper.py'], 'evidence_ids': symbols['normalize']['evidence_ids']},
    ]}
    snap['system_model'] = build_system_model(raw, snap, set(snap['evidence']))
    snap['pages'] = [{'slug': 'normalization-behavior', 'title': '规范化机制', 'kind': 'mechanism',
                      'markdown': '# 规范化\n\n[实现](evidence:' + symbols['normalize']['evidence_ids'][0] + ')',
                      'evidence_ids': symbols['normalize']['evidence_ids']}]
    validate_snapshot(snap)
    main.store.publish(snap)
    return client, snap, symbols, raw


def test_semantic_components_expand_to_members_and_keep_edge_provenance(enriched):
    client, snap, _, _ = enriched
    base = f'/api/v1/snapshots/{snap["id"]}'
    graph = client.get(base + '/graph', params={'view': 'system', 'limit': 1}).json()
    assert graph['total_nodes'] == 2 and graph['next_cursor'] == 1
    second = client.get(base + '/graph', params={'view': 'system', 'cursor': 1, 'limit': 1}).json()
    assert graph['nodes'][0]['id'] != second['nodes'][0]['id']
    graph = client.get(base + '/graph', params={'view': 'system'}).json()
    assert {n['name'] for n in graph['nodes']} == {'输入处理编排', '文本规范化'}
    assert graph['edges'] and all(e['status'] == 'inferred' and e['underlying_edge_ids'] for e in graph['edges'])
    for component in graph['nodes']:
        members = client.get(base + '/graph', params={'view': 'code', 'level': 2, 'focus_node_id': component['id']}).json()
        assert {n['id'] for n in members['nodes']} == set(component['member_ids'])
        assert client.get(base + '/nodes/' + component['id']).json()['summary'] == component['summary']
    assert client.get(base + '/graph', params={'graph_revision': 'other'}).status_code == 409
    assert client.get(base + '/graph', params={'focus_node_id': 'another-snapshot-node'}).status_code == 404


def test_code_graph_pagination_does_not_lose_nodes(enriched):
    client, snap, _, _ = enriched
    cursor = 0; found = []
    while cursor is not None:
        graph = client.get(f'/api/v1/snapshots/{snap["id"]}/graph', params={'view': 'code', 'level': 3, 'limit': 2, 'cursor': cursor}).json()
        found.extend(n['id'] for n in graph['nodes'])
        cursor = graph['next_cursor']
    assert len(found) == len(set(found)) == len([n for n in snap['nodes'] if n['kind'] in {'function', 'class'}])


def test_source_deep_link_keeps_target_visible_with_a_one_node_page(enriched):
    client, snap, symbols, _ = enriched
    # trim normally sorts after normalize, but a deep link must show trim.
    graph = client.get(f'/api/v1/snapshots/{snap["id"]}/graph', params={
        'view': 'code', 'level': 3, 'focus_node_id': symbols['trim']['id'], 'limit': 1}).json()
    assert graph['nodes'][0]['id'] == symbols['trim']['id']
    assert graph['next_cursor'] == 1


def test_selected_entry_crosses_files_and_reports_limits(enriched):
    client, snap, symbols, _ = enriched
    base = f'/api/v1/snapshots/{snap["id"]}'
    entries = client.get(base + '/entrypoints', params={'q': 'run'}).json()
    assert entries['items'][0]['node_id'] == symbols['run']['id']
    response = client.get(base + '/flows/trace', params={'entry_node_id': symbols['run']['id'], 'depth': 4})
    assert response.status_code == 200, response.text
    trace = response.json()
    assert {'run', 'normalize', 'trim', 'prepare'} == {n['name'] for n in trace['nodes']}
    assert all(e['status'] == 'inferred' for e in trace['edges'])
    assert any(b['reason'] == 'unresolved_call' for b in trace['boundaries'])
    limited = client.get(base + '/flows/trace', params={'entry_node_id': symbols['run']['id'], 'depth': 1}).json()
    assert limited['truncated'] and any(b['reason'] == 'depth_limit' for b in limited['boundaries'])
    tiny = client.get(base + '/flows/trace', params={'entry_node_id': symbols['run']['id'], 'node_limit': 2}).json()
    assert tiny['truncated'] and len(tiny['nodes']) == 2
    ids = {n['id'] for n in tiny['nodes']}
    assert all(e['source_id'] in ids and e['target_id'] in ids for e in tiny['edges'])
    assert client.get(base + '/flows/trace', params={'entry_node_id': 'foreign-node'}).status_code == 404
    assert client.get(base + '/flows/trace', params={'entry_node_id': symbols['run']['id'], 'depth': 999}).status_code == 422


def test_wiki_source_links_are_bidirectional_and_range_scoped(enriched):
    client, snap, symbols, _ = enriched
    base = f'/api/v1/snapshots/{snap["id"]}'
    page = client.get(base + '/wiki/pages/normalization-behavior').json()
    assert page['kind'] == 'mechanism'
    assert symbols['normalize']['id'] in {n['id'] for n in page['related_nodes']}
    # Another function in the same file is not a supporting symbol for this quote.
    assert symbols['trim']['id'] not in {n['id'] for n in page['related_nodes']}
    eid = page['evidence_ids'][0]
    for selection in ({'node_id': symbols['normalize']['id']}, {'evidence_id': eid}):
        links = client.get(base + '/related', params=selection).json()
        assert links['pages'][0]['slug'] == page['slug']
        assert links['pages'][0]['evidence_ids'] == [eid]
    assert client.get(base + '/related', params={'node_id': symbols['trim']['id']}).json()['pages'] == []
    component = next(n for n in snap['system_model']['nodes'] if n['name'] == '文本规范化')
    assert client.get(base + '/related', params={'node_id': component['id']}).json()['pages'][0]['slug'] == page['slug']
    assert client.get(base + '/related', params={'evidence_id': 'foreign-evidence'}).status_code == 404
    assert client.get(base + '/wiki/pages/mechanisms').status_code == 404


@pytest.mark.parametrize('failure', ['unknown_path', 'foreign_evidence', 'overlap', 'wrong_component_evidence', 'fabricated_relation'])
def test_semantic_model_rejects_unsupported_members_and_relations(enriched, failure):
    _, snap, symbols, raw = enriched
    invalid = deepcopy(raw)
    if failure == 'unknown_path': invalid['components'][0]['paths'] = ['missing.py']
    if failure == 'foreign_evidence': invalid['components'][0]['evidence_ids'] = ['ev_foreign']
    if failure == 'overlap': invalid['components'][1]['paths'].append('main.py')
    if failure == 'wrong_component_evidence': invalid['components'][0]['evidence_ids'] = symbols['trim']['evidence_ids']
    if failure == 'fabricated_relation': invalid['relationships'] = [{'source': 'invented', 'target': 'normalization', 'kind': 'calls'}]
    with pytest.raises(EvidenceError):
        build_system_model(invalid, snap, set(snap['evidence']))


def test_architecture_rejects_a_valid_but_unrepresentative_fragment(enriched):
    _, snap, _, raw = enriched
    # A real failure mode: all citations are valid, but almost all implementation
    # files are omitted. Such a map must not pass publication validation.
    snap = deepcopy(snap)
    template = next(n for n in snap['nodes'] if n['kind'] == 'file')
    for i in range(30):
        node = deepcopy(template)
        node.update(id=f'file_extra_{i}', file_path=f'services/feature_{i}.py')
        snap['nodes'].append(node)
    with pytest.raises(EvidenceError, match='架构覆盖不足'):
        build_system_model(raw, snap, set(snap['evidence']))


def test_architecture_can_exclude_a_separately_owned_capability(enriched):
    _, snap, _, raw = enriched
    raw = deepcopy(raw)
    raw['components'][0].update(paths=[], patterns=['*.py'], exclude_patterns=['helper.py'])
    model = build_system_model(raw, snap, set(snap['evidence']))
    assert model['membership']['main.py'] != model['membership']['helper.py']
    assert sum(n['file_count'] for n in model['nodes']) == len(model['membership'])


def test_architecture_reports_all_component_conflicts_in_one_repair(enriched):
    _, snap, _, raw = enriched
    raw = deepcopy(raw)
    raw['components'][1]['paths'].append('main.py')
    third = deepcopy(raw['components'][0]);third.update(key='third', paths=['helper.py', 'main.py'])
    raw['components'].append(third)
    with pytest.raises(EvidenceError) as exc:
        build_system_model(raw, snap, set(snap['evidence']))
    assert 'input-orchestration 与 normalization' in str(exc.value)
    assert 'normalization 与 third' in str(exc.value)


def test_architecture_context_supplies_source_from_each_small_repository_area(enriched):
    _, snap, _, _ = enriched
    snap = deepcopy(snap)
    template = next(n for n in snap['nodes'] if n['kind'] == 'file')
    for area in ('api/routers', 'api/rag', 'src/components', 'src/hooks'):
        path = area + '/implementation.py'
        node = deepcopy(template)
        node.update(id='file_' + area, file_path=path)
        snap['nodes'].append(node)
        snap['sources'][path] = 'def execute():\n    return 1\n'
    pack = architecture_context(snap)
    assert {c['path'].rsplit('/', 1)[0] for c in pack['chunks'] if '/' in c['path']} == {
        'api/routers', 'api/rag', 'src/components', 'src/hooks'}
    for chunk in pack['chunks']:
        evidence = snap['evidence'][chunk['evidence_id']]
        assert evidence['snapshot_id'] == snap['id']
        assert evidence['file_path'] == chunk['path']
        assert chunk['text'] in snap['sources'][chunk['path']]

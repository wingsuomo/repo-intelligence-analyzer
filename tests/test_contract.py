import hashlib
import io
import json
import re
import subprocess
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apps.api import main
from apps.api.analyzer import analyze, uid
from apps.api.store import Store


def git(path, *args):
    return subprocess.check_output(['git', '-C', str(path), *args]).decode().strip()


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    repo_path = tmp_path / 'fixture'
    repo_path.mkdir()
    (repo_path / 'README.md').write_text('# Fixture\n\nA deterministic repository for evidence tests.\n')
    (repo_path / 'helper.py').write_text('def normalize(value):\n    return value.strip()\n')
    (repo_path / 'main.py').write_text('from helper import normalize\n\ndef prepare(value):\n    return value.lower()\n\ndef run(value):\n    return normalize(prepare(value))\n')
    (repo_path / 'ui.ts').write_text("import { clean } from './util';\nexport function show(value: string) { return clean(value); }\n")
    (repo_path / 'util.ts').write_text('export function clean(value: string) { return value.trim(); }\n')
    git(repo_path, 'init', '-q')
    git(repo_path, 'add', '.')
    git(repo_path, '-c', 'user.name=Contract Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'Fixture baseline')
    monkeypatch.setattr(main, 'store', Store(tmp_path / 'data'))
    monkeypatch.setattr(main, 'ALLOWED_ROOT', tmp_path)
    monkeypatch.setenv('REPO_BOOTSTRAP', '0')
    monkeypatch.setenv('REPO_LLM_PROVIDER','none')
    monkeypatch.setenv('REPO_EMBEDDING_PROVIDER','none')
    repo = main.register(str(repo_path))
    snap = analyze(repo, 'HEAD', lambda *args: None)
    main.store.publish(snap)
    return TestClient(main.app), repo, snap, repo_path


def test_structure_and_candidates_have_different_certainty(fixture):
    client, repo, snap, path = fixture
    assert any(n['name']=='show' and n['kind']=='function' for n in snap['nodes'])
    assert any(e['kind']=='imports' and e['status']=='source_verified' for e in snap['edges'])
    assert any(e['kind']=='calls' for e in snap['edges'])
    assert all(e['status']=='inferred' for e in snap['edges'] if e['kind']=='calls')
    assert not snap['coverage']['parse_errors']


def test_working_tree_changes_do_not_change_snapshot_source(fixture):
    client, repo, snap, path = fixture
    (path / 'main.py').write_text('raise RuntimeError("uncommitted")\n')
    result = client.get(f'/api/v1/snapshots/{snap["id"]}/source', params={'path':'main.py', 'start_line':1, 'end_line':7})
    assert result.status_code==200
    assert 'uncommitted' not in result.json()['content']
    assert result.json()['commit_sha']==snap['commit_sha']
    assert analyze(repo, 'HEAD', lambda *a: None)['sources']['main.py']==snap['sources']['main.py']


def test_all_evidence_hashes_replay_at_exact_lines(fixture):
    client, repo, snap, path = fixture
    for evidence in snap['evidence'].values():
        result = client.get(f'/api/v1/snapshots/{snap["id"]}/source', params={'path':evidence['file_path'], **evidence['range']})
        assert result.status_code==200
        assert result.json()['content_hash']==evidence['content_hash']


@pytest.mark.parametrize('source_path',['../../etc/passwd','/etc/passwd','missing.py','main.py/../helper.py'])
def test_source_rejects_unindexed_paths(fixture, source_path):
    client, repo, snap, path = fixture
    result=client.get(f'/api/v1/snapshots/{snap["id"]}/source',params={'path':source_path})
    assert result.status_code==404
    assert result.json()['error']['code']=='SOURCE_NOT_FOUND'


@pytest.mark.parametrize('start,end',[(0,2),(4,2),(500,501)])
def test_source_rejects_invalid_ranges(fixture,start,end):
    client, repo, snap, path = fixture
    assert client.get(f'/api/v1/snapshots/{snap["id"]}/source',params={'path':'main.py','start_line':start,'end_line':end}).status_code==422


def test_cross_snapshot_evidence_is_rejected_and_comparison_is_real(fixture):
    client, repo, first, path = fixture
    (path/'helper.py').write_text('def normalize(value):\n    return value.strip().lower()\n')
    git(path,'add','helper.py')
    git(path,'-c','user.name=Contract Fixture','-c','user.email=fixture@example.invalid','commit','-qm','Change helper')
    second=analyze(repo,'HEAD',lambda *a:None)
    main.store.publish(second)
    eid=next(iter(first['evidence']))
    assert client.get(f'/api/v1/snapshots/{second["id"]}/evidence/{eid}').status_code==404
    diff=client.get(f'/api/v1/repos/{repo["id"]}/compare',params={'from':first['id'],'to':second['id']}).json()
    assert diff['changes']==[{'path':'helper.py','change':'modified'}]
    assert main.snapshot(first['id'])['sources']['helper.py']!=main.snapshot(second['id'])['sources']['helper.py']


def test_graph_has_no_dangling_edges_and_search_has_empty_state(fixture):
    client, repo, snap, path = fixture
    graph=client.get(f'/api/v1/snapshots/{snap["id"]}/graph',params={'level':2}).json()
    ids={n['id'] for n in graph['nodes']}
    assert all(e['source_id'] in ids and e['target_id'] in ids for e in graph['edges'])
    assert graph['graph_revision']==snap['graph_revision']
    assert client.get(f'/api/v1/snapshots/{snap["id"]}/graph',params={'q':'definitely_missing'}).json()['nodes']==[]


def test_cancel_is_idempotent_and_cannot_publish(fixture):
    client, repo, snap, path = fixture
    job=dict(id='job_cancel',job_id='job_cancel',repo_id=repo['id'],ref='HEAD',stage='SUBMITTED',status='SUBMITTED')
    main.store.put('jobs',job)
    assert client.post('/api/v1/jobs/job_cancel/cancel').json()['status']=='CANCEL_REQUESTED'
    assert client.post('/api/v1/jobs/job_cancel/cancel').status_code==200
    main.run_job('job_cancel')
    assert main.store.get('jobs','job_cancel')['status']=='CANCELLED'
    assert main.get_repo(repo['id'])['active_snapshot_id']==snap['id']


def test_job_events_are_ordered_replayable_and_submission_idempotent(fixture):
    client, repo, snap, path = fixture
    url=f'/api/v1/repos/{repo["id"]}/analyses'
    first=client.post(url,json={'ref':'HEAD'},headers={'Idempotency-Key':'fixture-once'}).json()
    assert client.post(url,json={'ref':'HEAD'},headers={'Idempotency-Key':'fixture-once'}).json()['id']==first['id']
    deadline=time.monotonic()+10
    while time.monotonic()<deadline:
        status=main.store.get('jobs',first['id'])['status']
        if status in main.TERMINAL:
            break
        time.sleep(.02)
    assert status=='COMPLETED'
    events=main.store.events(first['id'])
    assert [e['seq'] for e in events]==list(range(1,len(events)+1))
    response=client.get(f'/api/v1/jobs/{first["id"]}/events',headers={'Last-Event-ID':str(len(events)-1)})
    assert response.text.count('\nevent:')==1
    assert 'job.completed' in response.text


def test_failed_analysis_keeps_previous_publication(fixture,monkeypatch):
    client, repo, snap, path = fixture
    def broken(*args):
        raise ValueError('fixture parser failure')
    monkeypatch.setattr(main,'analyze',broken)
    main.store.put('jobs',dict(id='job_failure',repo_id=repo['id'],ref='HEAD',status='SUBMITTED',stage='SUBMITTED'))
    main.run_job('job_failure')
    assert main.store.get('jobs','job_failure')['status']=='FAILED'
    assert main.get_repo(repo['id'])['active_snapshot_id']==snap['id']


def test_export_contains_same_snapshot_and_replayable_sources(fixture):
    client, repo, snap, path = fixture
    result=client.get(f'/api/v1/snapshots/{snap["id"]}/exports')
    assert result.status_code==200
    with zipfile.ZipFile(io.BytesIO(result.content)) as archive:
        assert json.loads(archive.read('manifest.json'))['snapshot_id']==snap['id']
        assert json.loads(archive.read('graph.json'))['snapshot_id']==snap['id']
        assert 'architecture.mmd' in archive.namelist()
        assert archive.read('sources/main.py').decode()==snap['sources']['main.py']
        assert 'evidence:' not in archive.read('overview.md').decode()


def test_origin_and_import_boundaries(fixture):
    client, repo, snap, path = fixture
    assert client.post('/api/v1/repos',json={'source':'/etc'}).status_code==403
    assert client.post('/api/v1/repos',json={'source':'https://localhost/repo/test'}).status_code==400
    assert client.post('/api/v1/repos',json={'source':str(path)},headers={'Origin':'https://untrusted.example'}).status_code==403


def test_ask_does_not_claim_a_language_model_answer(fixture):
    client, repo, snap, path = fixture
    result=client.post(f'/api/v1/snapshots/{snap["id"]}/questions',json={'question':'prepare'}).json()
    assert result['mode']=='keyword_retrieval'
    assert result['claims']
    assert all(eid in snap['evidence'] for claim in result['claims'] for eid in claim['evidence_ids'])
    assert result['warnings']


def test_wiki_and_node_citations_resolve_in_the_same_snapshot(fixture):
    client, repo, snap, path = fixture
    base = f'/api/v1/snapshots/{snap["id"]}'
    for page in client.get(base+'/wiki/catalog').json():
        result = client.get(base+'/wiki/pages/'+page['slug'])
        assert result.status_code == 200
        page = result.json()
        citations = set(re.findall(r'evidence:(ev_[a-z0-9]+)', page['markdown']))
        assert citations == set(page['evidence_ids'])
        for eid in citations:
            evidence = client.get(base+'/evidence/'+eid).json()
            assert evidence['snapshot_id'] == snap['id']
    symbol = next(n for n in snap['nodes'] if n['name']=='run')
    response = client.get(base+'/nodes/'+symbol['id'])
    assert response.status_code == 200
    assert response.json()['evidence_ids'] == symbol['evidence_ids']


def test_dynamic_wiki_catalog_preserves_topic_kind(fixture):
    """The mechanisms action must resolve a model-chosen slug by its topic."""
    from copy import deepcopy
    client, _, original, _ = fixture
    snap = deepcopy(original)
    snap['id'] = 'dynamic-catalog'
    snap['pages'] = [dict(slug='how-normalization-works', title='输入规范化', markdown='# Mechanism', evidence_ids=[])]
    snap['catalog'] = {'chapters': [dict(slug='how-normalization-works', title='输入规范化', kind='mechanism')]}
    main.store.publish(snap)
    catalog = client.get('/api/v1/snapshots/dynamic-catalog/wiki/catalog').json()
    assert catalog == [dict(slug='how-normalization-works', title='输入规范化', kind='mechanism')]


def test_same_commit_parser_upgrade_is_not_a_code_change(fixture):
    from copy import deepcopy
    client, repo, current, _ = fixture
    previous = deepcopy(current)
    previous['id'] = 'before-parser-fix'
    previous['parser_version'] = 'old-parser'
    previous['sources'].pop('helper.py')
    previous['nodes'] = [n for n in previous['nodes'] if n['file_path'] != 'helper.py']
    main.store.publish(previous)
    diff = client.get(f'/api/v1/repos/{repo["id"]}/compare', params={'from': previous['id'], 'to': current['id']}).json()
    assert diff['changes'] == [], 'The Git commit did not change; recovered coverage is not added code'
    assert diff['comparison_compatibility'] == 'file_level'
    assert diff['symbols']['added'] == []
    assert diff['analysis_changes']['indexed_added'] == ['helper.py']
    assert 'parser_version' in diff['compatibility_reasons']


def test_parser_upgrade_keeps_real_git_changes(fixture):
    from copy import deepcopy
    client, repo, original, path = fixture
    previous = deepcopy(original)
    previous['id'] = 'old-parser-with-gap'
    previous['parser_version'] = 'old-parser'
    previous['sources'].pop('helper.py')
    main.store.publish(previous)
    (path / 'main.py').write_text(original['sources']['main.py'].replace('value.lower()', 'value.upper()'))
    git(path, 'add', 'main.py')
    git(path, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'Real change')
    current = analyze(repo, 'HEAD', lambda *args: None)
    main.store.publish(current)
    diff = client.get(f'/api/v1/repos/{repo["id"]}/compare', params={'from': previous['id'], 'to': current['id']}).json()
    assert diff['changes'] == [{'path': 'main.py', 'change': 'modified'}]
    assert diff['comparison_compatibility'] == 'file_level'

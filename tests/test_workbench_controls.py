"""Native dialogs and model transports are stubbed here; UI acceptance is separate."""
import json
import subprocess
from dataclasses import replace
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from apps.api import local_picker, main
from apps.api.store import Store
from services.intelligence.config import Settings
from services.intelligence.model_catalog import question_models, settings_for_model


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'store', Store(tmp_path / 'data'))
    monkeypatch.setattr(main, 'ALLOWED_ROOT', tmp_path)
    monkeypatch.setenv('CODEX_HOME', str(tmp_path / 'codex'))
    monkeypatch.setattr(Settings, 'load', classmethod(lambda cls: Settings(
        llm_provider='codex-cli', llm_model='codex:default', llm_models=('codex:alternate',),
        embedding_provider='fastembed', embedding_model='original-embedding')))
    return TestClient(main.app)


def test_model_catalog_filters_hidden_and_malformed_cache(tmp_path, monkeypatch):
    monkeypatch.setenv('CODEX_HOME', str(tmp_path))
    (tmp_path / 'models_cache.json').write_text(json.dumps({'models': [
        {'slug': 'default', 'display_name': 'Default', 'visibility': 'list', 'supported_in_api': True},
        {'slug': 'alternate', 'display_name': 'Alternate', 'visibility': 'list', 'supported_in_api': True},
        {'slug': 'hidden', 'visibility': 'hide', 'supported_in_api': True},
        {'slug': 'unsupported', 'visibility': 'list', 'supported_in_api': False},
        {'slug': 'bad\nname', 'visibility': 'list', 'supported_in_api': True}, None,
    ]}))
    settings = Settings(llm_provider='codex-cli', llm_model='codex:default')
    catalog = question_models(settings)
    assert [m['id'] for m in catalog['models']] == ['codex:default', 'codex:alternate']
    assert catalog['source'] == 'codex_cache'
    assert settings_for_model(settings, 'codex:alternate').llm_model == 'codex:alternate'
    (tmp_path / 'models_cache.json').write_text('broken')
    assert [m['id'] for m in question_models(settings)['models']] == ['codex:default']
    assert question_models(Settings())['models'] == []


def test_configured_models_override_cache_and_do_not_expose_credentials(client):
    result = client.get('/api/v1/models').json()
    assert [m['id'] for m in result['models']] == ['codex:default', 'codex:alternate']
    settings = Settings(llm_provider='openai', llm_model='default', llm_models=('second',),
                        llm_api_key='private-key', llm_base_url='https://private.invalid/v1')
    serialized = json.dumps(question_models(settings))
    assert 'private-key' not in serialized and 'private.invalid' not in serialized


def test_question_selection_reaches_generator_settings_and_is_request_local(client, monkeypatch):
    main.store.put('snapshots', {'id': 's', 'retrieval': {'mode': 'fixture'}})
    seen = []
    def answer(snapshot, store, settings, question):
        seen.append(settings)
        return dict(mode='model_grounded', answer='fixture', claims=[], warnings=[])
    monkeypatch.setattr(main, 'answer_question', answer)
    result = client.post('/api/v1/snapshots/s/questions', json={'question': 'test', 'model': 'codex:alternate'})
    assert result.status_code == 200
    assert seen[0].llm_model == 'codex:alternate'
    assert seen[0].embedding_model == 'original-embedding'
    assert result.json()['model'] == {'id': 'codex:alternate', 'provider': 'codex-cli'}
    assert main.store.get('answers', result.json()['id'])['model'] == result.json()['model']
    assert client.post('/api/v1/snapshots/s/questions', json={'question': 'next'}).status_code == 200
    assert seen[1].llm_model == Settings.load().llm_model == 'codex:default'
    invalid = client.post('/api/v1/snapshots/s/questions', json={'question': 'test', 'model': 'not-allowed'})
    assert invalid.status_code == 400 and invalid.json()['error']['code'] == 'MODEL_NOT_ALLOWED'
    assert len(seen) == 2


def test_model_request_without_index_is_not_silently_downgraded(client):
    main.store.put('snapshots', {'id': 's'})
    response = client.post('/api/v1/snapshots/s/questions', json={'question': 'test', 'model': 'codex:alternate'})
    assert response.status_code == 409


def test_directory_selection_cancel_validation_and_origin(client, tmp_path, monkeypatch):
    repo = tmp_path / '带空格 repo'; repo.mkdir()
    subprocess.run(['git', 'init', '-q', str(repo)], check=True)
    monkeypatch.setattr(local_picker, 'choose_directory', lambda root: str(repo))
    url = '/api/v1/local/directory-picker'
    result = client.post(url).json()
    assert result == {'path': str(repo), 'cancelled': False}
    assert main.store.all('repos') == []  # Selection alone never imports or analyzes.
    assert client.post(url, headers={'Origin': 'https://untrusted.invalid'}).status_code == 403
    monkeypatch.setattr(local_picker, 'choose_directory', lambda root: None)
    assert client.post(url).json() == {'path': None, 'cancelled': True}
    monkeypatch.setattr(local_picker, 'choose_directory', lambda root: str(tmp_path))
    assert client.post(url).status_code == 400
    outside = tmp_path.parent / 'outside-selection'; outside.mkdir(exist_ok=True)
    (tmp_path / 'escape').symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr(local_picker, 'choose_directory', lambda root: str(tmp_path / 'escape'))
    assert client.post(url).status_code == 403


@pytest.mark.parametrize('worktree', [False, True])
def test_any_location_import_and_picker_accept_real_git_repositories(client, tmp_path, monkeypatch, worktree):
    monkeypatch.setattr(main, 'ALLOWED_ROOT', None)
    repo = tmp_path / '外部 Git 仓库'; repo.mkdir()
    assert not repo.is_relative_to(main.ROOT.parent)
    subprocess.run(['git', 'init', '-q', str(repo)], check=True)
    (repo / 'entry.py').write_text('def entry():\n    return 42\n')
    main.git(repo, 'add', '.')
    main.git(repo, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'Fixture')
    if worktree:
        target = tmp_path / '外部 worktree'
        main.git(repo, 'worktree', 'add', '-qb', 'selection-test', str(target))
        repo = target
        assert (repo / '.git').is_file()
    url = '/api/v1/local/directory-picker'
    info = client.get(url).json()
    assert info['allowed_root'] is None and info['start_directory']
    monkeypatch.setattr(local_picker, 'choose_directory', lambda root: str(repo))
    assert client.post(url).json() == {'path': str(repo.resolve()), 'cancelled': False}
    imported = client.post('/api/v1/repos', json={'source': str(repo)})
    assert imported.status_code == 201
    alias = tmp_path / 'repo-link'; alias.symlink_to(repo, target_is_directory=True)
    assert client.post('/api/v1/repos', json={'source': str(alias)}).json()['id'] == imported.json()['id']
    snapshot = main.analyze(main.get_repo(imported.json()['id']), 'HEAD', lambda *args: None)
    assert snapshot['sources']['entry.py'] == 'def entry():\n    return 42\n'
    assert not snapshot['coverage']['parse_errors']


def test_unrestricted_import_still_rejects_non_git_and_broken_git(client, tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'ALLOWED_ROOT', None)
    assert client.post('/api/v1/repos', json={'source': str(tmp_path / 'missing')}).status_code == 400
    assert client.post('/api/v1/repos', json={'source': str(tmp_path)}).status_code == 400
    (tmp_path / '.git').mkdir()
    assert client.post('/api/v1/repos', json={'source': str(tmp_path)}).status_code == 400


def test_native_dialog_cancel_busy_timeout_and_safe_arguments(monkeypatch, tmp_path):
    monkeypatch.setattr(local_picker, 'supported', lambda: True)
    captured = []
    def run(args, **kwargs):
        captured.append((args, kwargs))
        return SimpleNamespace(returncode=0, stdout='\n')
    monkeypatch.setattr(local_picker.subprocess, 'run', run)
    assert local_picker.choose_directory(tmp_path) is None
    assert captured[0][0] == ['/usr/bin/osascript', '-e', local_picker.SCRIPT, str(tmp_path)]
    assert 'shell' not in captured[0][1]
    with local_picker.PICKER_LOCK:
        with pytest.raises(local_picker.PickerError) as exc:
            local_picker.choose_directory(tmp_path)
        assert exc.value.status == 409
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired('osascript', 180)
    monkeypatch.setattr(local_picker.subprocess, 'run', timeout)
    with pytest.raises(local_picker.PickerError, match='超时'):
        local_picker.choose_directory(tmp_path)
    assert not local_picker.PICKER_LOCK.locked()


@pytest.fixture
def queued_analysis(client, monkeypatch, tmp_path):
    main.store.put('repos', dict(id='repo-models', name='Models', path=str(tmp_path), source=str(tmp_path)))
    queued = []
    monkeypatch.setattr(main, 'pool', SimpleNamespace(submit=lambda fn, jid: queued.append(jid)))
    return client, '/api/v1/repos/repo-models/analyses', queued


def test_analysis_model_is_persisted_and_deduplication_respects_configuration(queued_analysis):
    client, url, queued = queued_analysis
    first = client.post(url, json={'ref': 'HEAD', 'model': 'codex:alternate'}, headers={'Idempotency-Key': 'selected'})
    assert first.status_code == 202
    job = first.json()
    assert job['model'] == {'provider': 'codex-cli', 'id': 'codex:alternate'}
    assert main.store.get('jobs', job['id'])['model'] == job['model']
    assert client.post(url, json={'model': 'codex:alternate'}).json()['id'] == job['id']
    assert client.post(url, json={'model': 'codex:alternate'}, headers={'Idempotency-Key': 'selected'}).json()['id'] == job['id']
    other = client.post(url, json={}).json()
    assert other['id'] != job['id'] and other['model']['id'] == 'codex:default'
    assert other['configuration_id'] != job['configuration_id']
    conflict = client.post(url, json={'model': 'codex:default'}, headers={'Idempotency-Key': 'selected'})
    assert conflict.status_code == 409
    assert client.post(url, json={'model': 'not-allowed'}).status_code == 400
    assert len(queued) == 2


def test_retry_pins_model_when_default_and_catalog_change(queued_analysis, monkeypatch):
    client, url, queued = queued_analysis
    job = client.post(url, json={'model': 'codex:alternate'}).json()
    job.update(status='FAILED', commit_sha='a' * 40)
    main.store.put('jobs', job)
    original = Settings.load()
    changed = replace(original, llm_model='codex:new-default', llm_models=())
    monkeypatch.setattr(Settings, 'load', classmethod(lambda cls: changed))
    retry = client.post(f'/api/v1/jobs/{job["id"]}/retry')
    assert retry.status_code == 202
    assert retry.json()['id'] == job['id']
    assert retry.json()['model']['id'] == 'codex:alternate'
    assert retry.json()['configuration_id'] == job['configuration_id']
    assert client.post(f'/api/v1/jobs/{job["id"]}/retry').status_code == 409
    assert queued == [job['id'], job['id']]


def test_incompatible_retry_uses_new_checkpoints_but_same_commit_and_model(queued_analysis, monkeypatch):
    client, url, queued = queued_analysis
    job = client.post(url, json={'model': 'codex:alternate'}).json()
    job.update(status='FAILED', commit_sha='a' * 40)
    main.store.put('jobs', job)
    changed = replace(Settings.load(), embedding_model='different-embedding')
    monkeypatch.setattr(Settings, 'load', classmethod(lambda cls: changed))
    retry = client.post(f'/api/v1/jobs/{job["id"]}/retry')
    assert retry.status_code == 202
    replacement = retry.json()
    assert replacement['id'] != job['id']
    assert replacement['ref'] == job['commit_sha'] and replacement['model'] == job['model']
    assert replacement['configuration_id'] != job['configuration_id']
    changed = replace(changed, llm_provider='none')
    assert client.post(f'/api/v1/jobs/{job["id"]}/retry').status_code == 409
    assert len(queued) == 2

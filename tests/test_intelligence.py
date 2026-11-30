"""Contract tests use scripted model outputs; real-model acceptance is separate."""
import json
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest

from apps.api.analyzer import analyze
from apps.api.store import Store
from services.intelligence import prompts
from services.intelligence.config import Settings
from services.intelligence.evidence import EvidenceError,ground_snippet,validate_claims,validate_snapshot
from services.intelligence.retrieval import build_index,load_index
from services.intelligence.workflow import SourceTools,generate_snapshot,incremental_plan,ground_flow
from services.intelligence.workflow import execute
from services.intelligence.providers import ModelError


@pytest.fixture
def context(tmp_path):
    repo_path=tmp_path/'repo';repo_path.mkdir()
    for f in (Path(__file__).parent/'fixtures/receipt_flow').iterdir():
        if f.is_file(): (repo_path/f.name).write_bytes(f.read_bytes())
    def git(*args):
        return subprocess.check_output(['git','-C',str(repo_path),*args]).decode().strip()
    git('init','-q');git('add','.')
    git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','Baseline')
    repo={'id':'receipt','name':'Receipt Flow','path':str(repo_path)}
    snapshot=analyze(repo,'HEAD',lambda *a:None)
    store=Store(tmp_path/'data');store.put('repos',repo)
    return snapshot,store,repo,git


def test_upstream_chunk_locations_persist_and_graph_search_expands_dependencies(context):
    snapshot,store,*_=context
    index=build_index(snapshot,store,Settings())
    pack=index.search('charge approved',limit=6)
    assert {'checkout.py','gateway.py'} <= {c['path'] for c in pack['chunks']}
    assert any('graph' in c['channels'] for c in pack['chunks'])
    for c in index.chunks:
        assert c['text'] in snapshot['sources'][c['path']]
        assert c['evidence_id'] in snapshot['evidence']
    validate_snapshot(snapshot)
    reopened=Store(store.root)
    assert load_index(snapshot,reopened,Settings()).search('charge approved')['evidence_ids']==pack['evidence_ids']


def test_wrong_whole_snippet_and_cross_snapshot_claim_are_rejected(context):
    s,*_=context
    with pytest.raises(EvidenceError):
        ground_snippet(s,'pricing.py','def total_cents(items):\n    return 1000000')
    with pytest.raises(EvidenceError):
        ground_snippet(s,'../../etc/passwd','root')
    eid=ground_snippet(s,'pricing.py','    total = 0\n    for item in items:')
    assert s['evidence'][eid]['range']=={'start_line':3,'end_line':4}
    with pytest.raises(EvidenceError):validate_claims(s,[{'text':'claim','evidence_ids':['ev_invented']}],{eid})
    with pytest.raises(EvidenceError):validate_claims(s,[{'text':'claim','evidence_ids':[eid]}],set())
    assert validate_claims(s,[{'text':'claim','evidence_ids':[eid]}],{eid})[0]['status']=='inferred'


def test_source_tools_are_read_only_snapshot_scoped_and_budgeted(context):
    s,store,*_=context;index=build_index(s,store,Settings())
    tools=SourceTools(s,index,max_calls=2)
    assert 'error' in tools.call({'name':'read','path':'/etc/passwd'})
    read=tools.call({'name':'read','path':'pricing.py','start_line':1,'limit':99999})
    assert read['end_line']==len(s['sources']['pricing.py'].splitlines())
    assert 'budget' in tools.call({'name':'list'})['error']
    assert tools.calls==2


class ScriptedModel:
    def __init__(self,fail_on=None):self.calls=[];self.fail_on=fail_on
    def complete(self,system,payload):
        if system==prompts.ARCHITECTURE:
            self.calls.append({'phase':'architecture_map'})
            return {'components':[{'key':'receipt-service','name':'订单与收据服务','kind':'service',
                    'summary':'计算订单金额，调用支付并生成收据。','patterns':['*'],
                    'evidence_ids':payload['evidence_pack']['evidence_ids'][:1]}]}
        if system==prompts.CATALOG:
            self.calls.append({'phase':'catalog'})
            return {'chapters':[{'slug':kind,'title':kind,'kind':kind,'query':'place_order total charge receipt',
                                'paths':['checkout.py' if kind!='mechanism' else 'pricing.py']}
                               for kind in ['overview','architecture','flow','mechanism']]}
        if system==prompts.DOCUMENT:
            kind=payload['chapter']['kind']
            if self.fail_on==kind:raise RuntimeError('simulated transport interruption')
            self.calls.append({'phase':kind})
            eid=payload['evidence_pack']['evidence_ids'][0]
            return {'claims':[{'text':f'{kind} statement {i}','evidence_ids':[eid]} for i in range(3)],'limitations':[]}
        if system==prompts.FLOW:
            self.calls.append({'phase':'codemap'})
            return {'name':'checkout','steps':[{'label':'price','detail':'calculate','kind':'step','file_path':'checkout.py','snippet':'    total = total_cents(items)','next':[1]},
                {'label':'charge','detail':'charge','kind':'result','file_path':'checkout.py','snippet':"    payment = charge(total, approved=payment_approved)",'next':[]}],'limitations':['No runtime trace']}
        raise AssertionError(system)


@pytest.mark.parametrize('invalid', [None, {}, [], [None], [{'name':'list'}] * 5])
def test_invalid_tool_batch_is_rejected_then_corrected_within_round_budget(context, invalid):
    snapshot, store, *_ = context
    tools = SourceTools(snapshot, build_index(snapshot, store, Settings()))
    calls = []
    class Model:
        def complete(self, system, payload):
            calls.append(deepcopy(payload))
            return {'tools':invalid} if len(calls)==1 else {'finished':True}
    assert execute(Model(), '', {}, tools, 1) == {'finished':True}
    assert tools.calls == 0 and not tools.audit
    assert [p['budget']['rounds_remaining'] for p in calls] == [1, 0]
    assert calls[-1]['budget']['max_tools_per_round'] == 4
    assert '未执行任何工具' in calls[-1]['tool_exchanges'][0]['results'][0]['error']


def test_invalid_tool_batches_cannot_extend_model_or_source_budget(context):
    snapshot, store, *_ = context
    tools = SourceTools(snapshot, build_index(snapshot, store, Settings()))
    calls = []
    class Model:
        def complete(self, system, payload):
            calls.append(payload['budget']['rounds_remaining'])
            return {'tools':[{'name':'read', 'path':'checkout.py'}] * 5}
    with pytest.raises(ModelError, match='工具轮数预算'):
        execute(Model(), '', {}, tools, 1)
    assert calls == [1, 0] and tools.calls == 0


def test_chapter_checkpoint_resume_and_atomic_publication(context):
    original,store,repo,_=context
    settings=Settings(llm_provider='openai',llm_model='scripted-fixture',llm_base_url='https://example.invalid/v1')
    model=ScriptedModel(fail_on='flow')
    with pytest.raises(RuntimeError):
        generate_snapshot(deepcopy(original),store,settings,'job',lambda *a:None,lambda:None,model=model)
    assert store.checkpoint('job','chapter:overview')
    assert store.checkpoint('job','chapter:architecture')
    assert store.get('snapshots',original['id']) is None
    resumed=ScriptedModel()
    result=generate_snapshot(deepcopy(original),store,settings,'job',lambda *a:None,lambda:None,model=resumed)
    assert [c['phase'] for c in resumed.calls]==['flow','mechanism','codemap']
    assert all(p['mode']=='model_generated' for p in result['pages'])
    assert result['flows'][0]['flow_kind']=='business_flow'
    assert all(c['status']=='inferred' for e in result['explanations'] for c in e['claims'])
    validate_snapshot(result);store.publish(result)
    assert store.get('repos',repo['id'])['active_snapshot_id']==result['id']


def test_rejected_architecture_survives_interruption_and_resumes_with_feedback(context):
    original,store,_,_=context
    settings=Settings(llm_provider='openai',llm_model='scripted-fixture',llm_base_url='https://example.invalid/v1')

    class InterruptedArchitecture(ScriptedModel):
        def complete(self,system,payload):
            if system==prompts.ARCHITECTURE and 'rejected_output' in payload:
                raise RuntimeError('interrupted during architecture repair')
            result=super().complete(system,payload)
            if system==prompts.ARCHITECTURE:result['components'][0]['evidence_ids']=['ev_invented']
            return result

    with pytest.raises(RuntimeError):
        generate_snapshot(deepcopy(original),store,settings,'arch-recovery',lambda *a:None,lambda:None,model=InterruptedArchitecture())
    draft=store.checkpoint('arch-recovery','architecture_draft')
    assert draft['value']['components'][0]['evidence_ids']==['ev_invented']
    assert 'receipt-service' in draft['error']
    assert store.get('snapshots',original['id']) is None

    class ResumingArchitecture(ScriptedModel):
        def complete(self,system,payload):
            if system==prompts.ARCHITECTURE:
                assert payload['rejected_output']==draft['value']
                assert payload['validation_error']==draft['error']
                assert set(draft['evidence'])<=set(payload['allowed_evidence_ids'])
            return super().complete(system,payload)

    result=generate_snapshot(deepcopy(original),store,settings,'arch-recovery',lambda *a:None,lambda:None,model=ResumingArchitecture())
    assert result['system_model']['nodes']
    assert store.checkpoint('arch-recovery','system_model')
    validate_snapshot(result)


def test_parser_upgrade_rebuilds_model_artifacts_even_when_source_is_unchanged(context):
    original, store, *_ = context
    settings = Settings(llm_provider='openai', llm_model='scripted-fixture', llm_base_url='https://example.invalid/v1')
    old_input = deepcopy(original)
    old_input['parser_version'] = 'previous-parser'
    old_input['manifest']['parser_version'] = 'previous-parser'
    first = generate_snapshot(old_input, store, settings, 'old-parser', lambda *a: None, lambda: None, model=ScriptedModel())
    model = ScriptedModel()
    second = generate_snapshot(deepcopy(original), store, settings, 'new-parser', lambda *a: None,
                               lambda: None, previous=first, model=model)
    assert [call['phase'] for call in model.calls] == ['architecture_map', 'catalog', 'overview', 'architecture', 'flow', 'mechanism', 'codemap']
    assert second['incremental']['reused_chapters'] == []
    validate_snapshot(second)


def test_body_change_invalidates_callers_and_preserves_other_fingerprints(context):
    first,store,repo,git=context
    p=Path(repo['path'])/'pricing.py'
    p.write_text(p.read_text().replace('total = 0','total = 1'))
    git('add','.');git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','Change body')
    second=analyze(repo,'HEAD',lambda *a:None,previous=first)
    plan=incremental_plan(second,first)
    assert plan['changes']==[{'path':'pricing.py','change':'modified','level':'COSMETIC'}]
    assert {'pricing.py','checkout.py'}<=set(plan['affected_files'])
    assert 'reports.py' not in plan['affected_files']
    assert plan['reused_files']==5


def test_cancellation_never_publishes_and_keeps_checkpoint(context):
    s,store,*_=context
    settings=Settings(llm_provider='openai',llm_model='scripted-fixture',llm_base_url='https://example.invalid/v1')
    class Cancelled(Exception):pass
    def check():
        if store.checkpoint('cancel','chapter:overview'):raise Cancelled()
    with pytest.raises(Cancelled):generate_snapshot(s,store,settings,'cancel',lambda *a:None,check,model=ScriptedModel())
    assert store.checkpoint('cancel','chapter:overview')
    assert not store.all('snapshots')


def test_disconnected_or_invented_business_flow_is_rejected(context):
    s,store,*_=context
    tools=SourceTools(s,build_index(s,store,Settings()));tools.paths.add('checkout.py')
    value=ScriptedModel().complete(prompts.FLOW,{})
    value['steps'][0]['next']=[]
    with pytest.raises(EvidenceError,match='无法从第 0 步'):ground_flow(value,s,tools)
    value['steps'][0]['next']=[1]
    value['steps'][1]['snippet']='    receipt = invented_gateway()'
    with pytest.raises(EvidenceError,match='未完整匹配'):ground_flow(value,s,tools)


def test_retrieval_expands_function_body_without_reembedding(context):
    _,store,repo,git=context
    file=Path(repo['path'])/'span.py'
    file.write_text('def complicated_calculation():\n    """An important calculation entry point."""\n'+''.join(f'    value_{i} = {i}\n' for i in range(38))+'    return value_37\n')
    git('add','.');git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','Long function')
    snapshot=analyze(repo,'HEAD',lambda *a:None)
    index=build_index(snapshot,store,Settings())
    pack=index.search('complicated_calculation',limit=1)
    assert pack['chunks'][0]['path']=='span.py'
    assert 'return value_37' in pack['chunks'][0]['text']
    assert snapshot['evidence'][pack['chunks'][0]['evidence_id']]['method']=='symbol_context'
    assert store.retrieval_index(snapshot['id'])['summary']['embedded_chunks']==0


def test_unaffected_chapters_and_flow_rebase_without_model_calls(context):
    _,store,repo,git=context
    unrelated=Path(repo['path'])/'unrelated.txt';unrelated.write_text('A standalone note about weather.\n')
    git('add','.');git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','Unrelated note')
    settings=Settings(llm_provider='openai',llm_model='scripted-fixture',llm_base_url='https://example.invalid/v1')
    first=generate_snapshot(analyze(repo,'HEAD',lambda *a:None),store,settings,'first',lambda *a:None,lambda:None,model=ScriptedModel())
    unrelated.write_text('A changed standalone note about weather.\n')
    git('add','.');git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','Unrelated edit')
    model=ScriptedModel()
    second=generate_snapshot(analyze(repo,'HEAD',lambda *a:None,previous=first),store,settings,'second',lambda *a:None,lambda:None,previous=first,model=model)
    phases={c['phase'] for c in model.calls}
    assert {'overview','architecture'}<=phases
    assert not (phases&{'flow','mechanism','codemap'})
    assert set(second['incremental']['reused_chapters'])=={'flow','mechanism'}
    assert second['flows'][0]['reused_from']==first['id']
    assert second['flows'][0]['snapshot_id']==second['id']
    assert not (set(first['evidence'])&set(second['evidence']))
    validate_snapshot(second)


def test_checkpoint_cannot_mix_snapshots_or_configuration(context):
    s,store,*_=context
    generate_snapshot(deepcopy(s),store,Settings(),'bound',lambda *a:None,lambda:None)
    changed=deepcopy(s);changed['id']='different_snapshot'
    with pytest.raises(ValueError,match='检查点不属于'):
        generate_snapshot(changed,store,Settings(),'bound',lambda *a:None,lambda:None)


def test_restart_resumes_fixed_commit_from_structure_checkpoint(context,monkeypatch):
    from fastapi.testclient import TestClient
    from apps.api import main
    s,store,repo,git=context
    repo['source']=repo['path'];store.put('repos',repo)
    settings=Settings()
    job=dict(id='restart-job',repo_id=repo['id'],ref='HEAD',commit_sha=s['commit_sha'],configuration_id=settings.identity(),
             previous_snapshot_id=None,stage='DOCUMENTING',status='DOCUMENTING',cancel_requested=False)
    store.put('jobs',job);store.checkpoint(job['id'],'structure',s)
    queued=[]
    class Pool:
        def submit(self,fn,jid):queued.append((fn,jid))
    monkeypatch.setattr(main,'store',store);monkeypatch.setattr(main,'pool',Pool())
    monkeypatch.setattr(main.Settings,'load',lambda:settings);monkeypatch.setenv('REPO_BOOTSTRAP','0')
    with TestClient(main.app):
        assert queued==[(main.run_job,job['id'])]
        assert store.get('jobs',job['id'])['status']=='SUBMITTED'
    (Path(repo['path'])/'new.py').write_text('def new():\n    return 2\n')
    git('add','.');git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','New HEAD while interrupted')
    def forbidden_reparse(*a,**kw):raise AssertionError('Checkpoint should be reused')
    monkeypatch.setattr(main,'analyze',forbidden_reparse)
    main.run_job(job['id'])
    result=store.get('jobs',job['id'])
    assert result['status']=='COMPLETED'
    published=store.get('snapshots',result['snapshot_id'])
    assert published['commit_sha']==s['commit_sha']
    assert 'new.py' not in published['sources']


def test_selected_analysis_model_survives_worker_restart_and_checkpoint_resume(context, monkeypatch):
    from dataclasses import replace
    from fastapi.testclient import TestClient
    from apps.api import main
    from services.intelligence import workflow
    s, store, repo, git = context
    repo['source'] = repo['path']; store.put('repos', repo)
    settings = Settings(llm_provider='openai', llm_model='default', llm_models=('alternate',),
                        llm_base_url='https://fixture.invalid/v1')
    queued, received = [], []
    class Pool:
        def submit(self, fn, jid): queued.append(jid)
    class RecordingModel(ScriptedModel):
        def __init__(self, effective, check):
            super().__init__(fail_on='flow' if not received else None)
            received.append(effective)
    monkeypatch.setattr(main, 'store', store)
    monkeypatch.setattr(main, 'pool', Pool())
    monkeypatch.setattr(Settings, 'load', lambda: settings)
    monkeypatch.setattr(workflow, 'Generator', RecordingModel)
    monkeypatch.setenv('REPO_BOOTSTRAP', '0')
    client = TestClient(main.app)
    job = client.post(f'/api/v1/repos/{repo["id"]}/analyses', json={'model': 'alternate'}).json()
    main.run_job(job['id'])
    failed = store.get('jobs', job['id'])
    assert failed['status'] == 'FAILED'
    assert store.checkpoint(job['id'], 'chapter:overview')
    assert received[0].llm_model == 'alternate'
    # Restart with another global default and no alternate in the current catalog.
    settings = replace(settings, llm_model='different-default', llm_models=())
    failed.update(status='DOCUMENTING'); store.put('jobs', failed)
    queued.clear()
    with TestClient(main.app):
        assert queued == [job['id']]
    main.run_job(job['id'])
    finished = store.get('jobs', job['id'])
    assert finished['status'] == 'COMPLETED', finished.get('error')
    assert [effective.llm_model for effective in received] == ['alternate', 'alternate']
    assert finished['configuration_id'] == job['configuration_id']
    published = store.get('snapshots', finished['snapshot_id'])
    assert published['manifest']['models']['llm_model'] == 'alternate'
    assert published['commit_sha'] == s['commit_sha']
    assert Settings.load().llm_model == 'different-default'
    second = client.post(f'/api/v1/repos/{repo["id"]}/analyses', json={}).json()
    main.run_job(second['id'])
    other = store.get('jobs', second['id'])
    assert other['status'] == 'COMPLETED', other.get('error')
    assert other['snapshot_id'] != finished['snapshot_id']
    assert received[-1].llm_model == 'different-default'
    assert store.get('snapshots', finished['snapshot_id'])['manifest']['models']['llm_model'] == 'alternate'
    assert store.get('snapshots', other['snapshot_id'])['manifest']['models']['llm_model'] == 'different-default'

import asyncio
import hashlib
import io
import json
import os
import re
import subprocess
import threading
import uuid
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from .analyzer import ROOT, analyze, git, now, uid
from .models import (AnalysisInput, Evidence, GraphResponse, QuestionInput, RepoInput, SymbolNode, WikiPage,
                     CatalogItem, RelatedResources, EntryPointResponse, FlowTrace,
                     QuestionModels, LocalPickerInfo, LocalDirectorySelection)
from . import local_picker
from .store import Store
from services.intelligence.config import Settings
from services.intelligence.model_catalog import question_models, settings_for_model, settings_for_job
from services.intelligence.evidence import EvidenceError, validate_snapshot
from services.intelligence.providers import ModelError
from services.intelligence.workflow import generate_snapshot, answer_question, static_flows, incremental_plan
from services.intelligence.comparison import compare_snapshots
from services.intelligence.explorer import (wiki_catalog as project_catalog, all_nodes, find_node,
                                            graph_projection, entrypoints, trace_flow, related_resources)

STAGES = ['SUBMITTED', 'FETCHING', 'SCANNING', 'PARSING', 'INDEXING', 'ANALYZING', 'ARCHITECTURE', 'CATALOG', 'DOCUMENTING', 'FLOWING', 'VALIDATING', 'PUBLISHING']
TERMINAL = {'COMPLETED', 'PARTIAL', 'FAILED', 'CANCELLED'}
ALLOWED_ROOT = Path(os.environ['REPO_ALLOWED_ROOT']).expanduser().resolve() if os.environ.get('REPO_ALLOWED_ROOT') else None
store = Store(Path(os.environ.get('REPO_DATA_DIR', ROOT / 'var')))
pool = ThreadPoolExecutor(max_workers=2)
job_lock = threading.RLock()


def error(code, message, status=400):
    raise HTTPException(status, dict(code=code, message=message, retryable=status>=500, trace_id=uuid.uuid4().hex[:10]))


def get_repo(rid):
    repo = store.get('repos', rid)
    if not repo:
        error('NOT_FOUND', '仓库不存在', 404)
    return repo


def snapshot(sid):
    value = store.get('snapshots', sid)
    if not value:
        error('NOT_FOUND', '快照尚未发布或不存在', 404)
    return value


def public_repo(repo):
    result = {k: v for k, v in repo.items() if k != 'path'}
    current = store.get('snapshots', repo.get('active_snapshot_id', ''))
    if current:
        result.update(commit_sha=current['commit_sha'], purpose=current['purpose'], languages=current['languages'], coverage=current['coverage'], analyzed_at=current['created_at'], warnings=current['warnings'])
    else:
        result.update(commit_sha=None, purpose='等待首次分析', languages={}, coverage=None, warnings=[])
    return result


def local_repo_path(source):
    try:
        path = Path(source).expanduser().resolve()
    except (OSError, ValueError, RuntimeError):
        error('INVALID_REPO', '无法读取目录，请检查路径和访问权限')
    if ALLOWED_ROOT is not None and not path.is_relative_to(ALLOWED_ROOT):
        error('FETCH_DENIED', f'本地目录必须位于允许的工作区：{ALLOWED_ROOT}', 403)
    if not path.is_dir() or not (path / '.git').exists():
        error('INVALID_REPO', '请选择包含 .git 的本地仓库目录')
    try:
        if git(path, 'rev-parse', '--is-inside-work-tree').strip() != b'true':
            error('INVALID_REPO', '请选择有效的 Git 仓库或 worktree 目录')
    except (ValueError, OSError, subprocess.TimeoutExpired):
        error('INVALID_REPO', '无法读取 Git 仓库，请确认 .git 有效且当前用户有访问权限')
    return path


def register(source):
    if source.startswith('https://'):
        url = urlparse(source)
        if url.hostname not in {'github.com', 'gitlab.com', 'bitbucket.org'} or url.username or url.password or url.port or url.query or url.fragment or not re.fullmatch(r'/[\w.-]+/[\w.-]+/?', url.path):
            error('INVALID_REPO', '支持 GitHub、GitLab、Bitbucket 的公开 HTTPS 仓库地址')
        rid = uid('repo', source.rstrip('/'))
        path = store.root / 'clones' / rid
        name = url.path.rstrip('/').split('/')[-1].removesuffix('.git')
    else:
        path = local_repo_path(source)
        rid, name = uid('repo', str(path)), path.name
    existing = store.get('repos', rid)
    if existing:
        return existing
    value = dict(id=rid, name=name, path=str(path), source=source, active_snapshot_id=None, created_at=now())
    store.put('repos', value)
    return value


class Cancelled(Exception):
    pass


def run_job(jid):
    job = store.get('jobs', jid)
    repo = get_repo(job['repo_id'])

    def check():
        if store.get('jobs',jid).get('cancel_requested'):
            raise Cancelled()

    def stage(name, done=None, total=None):
        with job_lock:
            current = store.get('jobs', jid)
            if current.get('cancel_requested'):
                raise Cancelled()
            changed = current['stage'] != name
            current.update(stage=name, status=name, done=done, total=total, updated_at=now())
            store.put('jobs', current)
            store.event(jid, 'stage.started' if changed else 'stage.progress', dict(stage=name, done=done, total=total))

    try:
        check()
        settings=settings_for_job(Settings.load(),job);settings.validate()
        resolved_ref=job['ref']
        if job.get('configuration_id') and job['configuration_id']!=settings.identity():
            raise ValueError('模型配置已改变；请创建新分析以避免混用检查点')
        if repo['source'].startswith('https://') and not (Path(repo['path']) / '.git').exists():
            stage('FETCHING')
            Path(repo['path']).parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', '-c', 'protocol.file.allow=never', '-c', 'http.followRedirects=false', 'clone', '--no-checkout', '--depth=1', '--', repo['source'], repo['path']], check=True, capture_output=True, timeout=120, env={**os.environ, 'GIT_TERMINAL_PROMPT': '0'})
        if repo['source'].startswith('https://') and not job.get('commit_sha'):
            stage('FETCHING')
            subprocess.run(['git','-C',repo['path'],'-c','core.hooksPath=/dev/null','-c','protocol.file.allow=never',
                            '-c','http.followRedirects=false','fetch','--no-tags','--depth=1','--','origin',job['ref']],
                           check=True,capture_output=True,timeout=120,env={**os.environ,'GIT_TERMINAL_PROMPT':'0'})
            resolved_ref='FETCH_HEAD'
        if not job.get('commit_sha'):
            job.update(commit_sha=git(repo['path'],'rev-parse','--verify','--end-of-options',resolved_ref+'^{commit}').decode().strip(),
                       configuration_id=settings.identity(),previous_snapshot_id=repo.get('active_snapshot_id'))
            with job_lock:
                current=store.get('jobs',jid)
                current.update({k:job[k] for k in ['commit_sha','configuration_id','previous_snapshot_id']})
                store.put('jobs',current)
        previous = store.get('snapshots',job.get('previous_snapshot_id') or '')
        base=store.checkpoint(jid,'structure')
        if base is None:
            base=analyze(repo,job['commit_sha'],stage,previous=previous,
                         options={'intelligence_configuration':settings.identity()})
            base['ref']=job['ref']
            store.checkpoint(jid,'structure',base)
        existing=store.get('snapshots',base['id'])
        result=existing or generate_snapshot(base,store,settings,jid,stage,check,previous)
        validate_snapshot(result)
        stage('PUBLISHING')
        result['manifest']['job_id'] = jid
        with job_lock:
            if store.get('jobs', jid).get('cancel_requested'):
                raise Cancelled()
            store.publish(result)
            current = store.get('jobs', jid)
            current.update(status='PARTIAL' if result['warnings'] else 'COMPLETED', stage='COMPLETED', snapshot_id=result['id'], finished_at=now(), warnings=result['warnings'])
            store.put('jobs', current)
            store.event(jid, 'snapshot.published', dict(snapshot_id=result['id']))
            store.event(jid, 'job.partial' if result['warnings'] else 'job.completed', current)
    except Exception as exc:
        with job_lock:
            current = store.get('jobs', jid)
            cancelled = isinstance(exc, Cancelled)
            current.update(status='CANCELLED' if cancelled else 'FAILED', error=None if cancelled else str(exc)[:500], finished_at=now())
            store.put('jobs', current)
            store.event(jid, 'job.cancelled' if cancelled else 'stage.failed', current)


def submit(rid, ref='HEAD', idempotency_key=None, model=None):
    get_repo(rid)
    try:
        settings = settings_for_model(Settings.load(), model)
        settings.validate()
    except ValueError as exc:
        error('INVALID_ANALYSIS_MODEL', str(exc))
    configuration_id = settings.identity()
    with job_lock:
        jobs = [job for job in store.all('jobs') if job['repo_id'] == rid]
        if idempotency_key:
            for job in jobs:
                if job.get('idempotency_key') != idempotency_key:
                    continue
                if job['ref'] != ref or job.get('configuration_id') != configuration_id:
                    error('IDEMPOTENCY_CONFLICT', '此请求标识已用于其他版本或模型配置，请使用新的请求标识', 409)
                return job
        for job in jobs:
            if job['status'] not in TERMINAL and job['ref'] == ref and job.get('configuration_id') == configuration_id:
                return job
        jid = 'job_' + uuid.uuid4().hex[:16]
        job = dict(id=jid, job_id=jid, repo_id=rid, ref=ref, status='SUBMITTED', stage='SUBMITTED', snapshot_id=None, created_at=now(), done=None, total=None, error=None, idempotency_key=idempotency_key,configuration_id=configuration_id,
                   model=dict(provider=settings.llm_provider,id=settings.llm_model))
        store.put('jobs', job)
        store.event(jid, 'job.created', job)
        pool.submit(run_job, jid)
        return job


@asynccontextmanager
async def lifespan(app):
    # Resume a pinned commit from durable structure/catalog/chapter checkpoints.
    for job in store.all('jobs'):
        if job['status'] not in TERMINAL:
            if job.get('cancel_requested'):
                job.update(status='CANCELLED',finished_at=now())
                store.put('jobs',job)
                continue
            job.update(status='SUBMITTED',error=None,resumed_at=now())
            store.put('jobs', job)
            store.event(job['id'], 'job.resumed', job)
            pool.submit(run_job,job['id'])
    yield


app = FastAPI(title='Repo Intelligence', version='0.4.1', lifespan=lifespan)


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={'error': exc.detail if isinstance(exc.detail, dict) else {'code': 'REQUEST_ERROR', 'message': str(exc.detail)}})


@app.middleware('http')
async def local_boundary(request, call_next):
    if request.method in {'POST', 'PUT', 'PATCH', 'DELETE'}:
        origin = request.headers.get('origin')
        if origin and origin not in {'http://127.0.0.1:3007', 'http://localhost:3007', 'http://127.0.0.1:8007', 'http://localhost:8007'}:
            return JSONResponse({'error': {'code': 'ORIGIN_DENIED', 'message': '不允许的请求来源'}}, status_code=403)
    return await call_next(request)


@app.get('/api/v1/health')
def health():
    return dict(status='ok',mode='local',**Settings.load().public())


@app.get('/api/v1/settings')
def settings():
    return Settings.load().public()


@app.get('/api/v1/models', response_model=QuestionModels)
def models():
    return question_models(Settings.load())


@app.get('/api/v1/local/directory-picker', response_model=LocalPickerInfo)
def directory_picker_info():
    return dict(supported=local_picker.supported(), allowed_root=str(ALLOWED_ROOT) if ALLOWED_ROOT else None,
                start_directory=str(ALLOWED_ROOT or Path.home()))


@app.post('/api/v1/local/directory-picker', response_model=LocalDirectorySelection)
def directory_picker():
    try:
        selected = local_picker.choose_directory(ALLOWED_ROOT or Path.home())
    except local_picker.PickerError as exc:
        error('DIRECTORY_PICKER_FAILED', str(exc), exc.status)
    return dict(path=str(local_repo_path(selected)) if selected else None, cancelled=selected is None)


@app.get('/api/v1/repos')
def repos():
    return [public_repo(r) for r in store.all('repos')]


@app.post('/api/v1/repos', status_code=201)
def create_repo(data: RepoInput):
    return public_repo(register(data.source.strip()))


@app.get('/api/v1/repos/{rid}')
def repo_detail(rid: str):
    return public_repo(get_repo(rid))


@app.post('/api/v1/repos/{rid}/analyses', status_code=202)
def create_analysis(rid: str, data: AnalysisInput, request: Request):
    return submit(rid, data.ref, request.headers.get('Idempotency-Key'), data.model)


@app.get('/api/v1/repos/{rid}/snapshots')
def snapshots(rid: str):
    get_repo(rid)
    return [{k: s[k] for k in ['id', 'repo_id', 'commit_sha', 'ref', 'created_at', 'graph_revision', 'warnings']} for s in store.all('snapshots') if s['repo_id'] == rid]


@app.get('/api/v1/repos/{rid}/refs')
def refs(rid: str):
    repo = get_repo(rid)
    if not Path(repo['path']).exists():
        return []
    return [dict(sha=row.split('\t', 1)[0], message=row.split('\t', 1)[-1]) for row in git(repo['path'], 'log', '-8', '--format=%H%x09%s').decode().splitlines()]


@app.get('/api/v1/jobs')
def jobs(repo_id: str | None = None):
    return [j for j in store.all('jobs') if not repo_id or j['repo_id'] == repo_id][:60]


@app.get('/api/v1/jobs/{jid}')
def job_detail(jid: str):
    job = store.get('jobs', jid)
    if not job:
        error('NOT_FOUND', '任务不存在', 404)
    return dict(job, events=store.events(jid))


@app.post('/api/v1/jobs/{jid}/cancel')
def cancel(jid: str):
    with job_lock:
        job = job_detail(jid)
        job.pop('events', None)
        if job['status'] not in TERMINAL:
            job.update(cancel_requested=True, status='CANCEL_REQUESTED')
            store.put('jobs', job)
        return job


@app.post('/api/v1/jobs/{jid}/retry', status_code=202)
def retry(jid: str):
    with job_lock:
        job = job_detail(jid)
        if job['status'] not in TERMINAL:
            error('JOB_CONFLICT', '任务尚未结束', 409)
        try:
            settings = settings_for_job(Settings.load(), job)
            settings.validate()
        except ValueError as exc:
            error('ANALYSIS_CONFIGURATION_CHANGED', str(exc), 409)
        if job.get('configuration_id') != settings.identity():
            # Different endpoint/embedding/budget: new checkpoints, same commit/model.
            return submit(job['repo_id'], job.get('commit_sha') or job['ref'],
                          model=settings.llm_model if settings.llm_provider != 'none' else None)
        job.pop('events',None)
        job.update(status='SUBMITTED',cancel_requested=False,error=None,finished_at=None,retry_count=job.get('retry_count',0)+1)
        store.put('jobs',job);store.event(jid,'job.resumed',job);pool.submit(run_job,jid)
    return job


@app.get('/api/v1/jobs/{jid}/events')
async def events(jid: str, request: Request, after: int = Query(0, ge=0)):
    job_detail(jid)
    try:
        cursor = int(request.headers.get('last-event-id', after))
    except ValueError:
        error('INVALID_CURSOR', '事件序号必须是整数')

    async def stream():
        nonlocal cursor
        while not await request.is_disconnected():
            for item in store.events(jid, cursor):
                cursor = item['seq']
                yield f'id: {cursor}\nevent: {item["event"]}\ndata: {json.dumps(item, ensure_ascii=False)}\n\n'
            if store.get('jobs', jid)['status'] in TERMINAL:
                break
            yield ': heartbeat\n\n'
            await asyncio.sleep(1)
    return StreamingResponse(stream(), media_type='text/event-stream', headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})


@app.get('/api/v1/snapshots/{sid}/overview')
def overview(sid: str):
    s = snapshot(sid)
    system=s.get('system_model')
    return {k: v for k, v in s.items() if k not in {'sources', 'nodes', 'edges', 'evidence', 'pages','analysis','artifacts','flows','system_model'}} | dict(node_count=len(s['nodes']), edge_count=len(s['edges']), evidence_count=len(s['evidence']), modules=(system['nodes'] if system else sorted([n for n in s['nodes'] if n['kind']=='module'], key=lambda n: -n['file_count']))[:16], system_summary={'components':len(system['nodes']),'coverage':system['coverage'],'limitations':system['limitations']} if system else None)


@app.get('/api/v1/snapshots/{sid}/graph', response_model=GraphResponse)
def graph(sid: str, view: str='system', level: int=Query(1, ge=0, le=3), focus_node_id: str | None=None, q: str='', statuses: str='', edge_types: str='', cursor: int=Query(0,ge=0), limit: int=Query(30, ge=1, le=200), graph_revision: str | None=None):
    s = snapshot(sid)
    if view not in {'system','code'}:
        error('INVALID_VIEW','当前图谱支持 system / code；流程使用入口追踪。',422)
    if graph_revision and graph_revision!=s['graph_revision']:
        error('SNAPSHOT_CONFLICT','图谱版本与快照不一致',409)
    try:
        return graph_projection(s,view,level,focus_node_id,q,statuses,edge_types,cursor,limit)
    except KeyError:
        error('NOT_FOUND','聚焦节点不属于当前快照',404)


@app.get('/api/v1/snapshots/{sid}/nodes/{nid}', response_model=SymbolNode)
def node_detail(sid: str, nid: str):
    try:
        return find_node(snapshot(sid),nid)
    except KeyError:
        error('NOT_FOUND', '当前快照中没有此节点', 404)


@app.get('/api/v1/snapshots/{sid}/edges/{eid}')
def edge_detail(sid: str, eid: str):
    s=snapshot(sid)
    item = next((e for e in s['edges']+s.get('system_model',{}).get('edges',[]) if e['id']==eid), None)
    if not item:
        error('NOT_FOUND', '关系不存在', 404)
    return item


@app.get('/api/v1/snapshots/{sid}/neighbors/{nid}')
def neighbors(sid: str, nid: str):
    s = snapshot(sid)
    edges = [e for e in s['edges']+s.get('system_model',{}).get('edges',[]) if nid in {e['source_id'], e['target_id']}][:50]
    ids = {x for e in edges for x in (e['source_id'], e['target_id'])}
    return dict(edges=edges, nodes=[n for n in all_nodes(s) if n['id'] in ids])


@app.get('/api/v1/snapshots/{sid}/evidence/{eid}', response_model=Evidence)
def evidence_detail(sid: str, eid: str):
    e = snapshot(sid)['evidence'].get(eid)
    if not e:
        e=next((answer.get('evidence',{}).get(eid) for answer in store.all('answers') if answer.get('snapshot_id')==sid and eid in answer.get('evidence',{})),None)
    if not e or e['snapshot_id'] != sid:
        error('NOT_FOUND', '证据不属于当前快照', 404)
    return e


@app.get('/api/v1/snapshots/{sid}/source')
def source(sid: str, path: str, start_line: int=Query(1, ge=1), end_line: int=Query(100, ge=1)):
    # Only committed, indexed paths are addressable. Never read arbitrary disk paths.
    s = snapshot(sid)
    if path not in s['sources'] or '..' in Path(path).parts or Path(path).is_absolute():
        error('SOURCE_NOT_FOUND', '当前快照中没有此源码路径', 404)
    lines = s['sources'][path].splitlines() or ['']
    if end_line < start_line or start_line > len(lines):
        error('INVALID_RANGE', '源码行范围无效', 422)
    end_line = min(end_line, len(lines), start_line+499)
    content = '\n'.join(lines[start_line-1:end_line])
    return dict(snapshot_id=sid, commit_sha=s['commit_sha'], path=path, start_line=start_line, end_line=end_line, total_lines=len(lines), content=content, content_hash=hashlib.sha256(content.encode()).hexdigest())


@app.get('/api/v1/snapshots/{sid}/flows')
def flows(sid: str):
    s = snapshot(sid)
    return s.get('flows') or static_flows(s)


@app.get('/api/v1/snapshots/{sid}/entrypoints', response_model=EntryPointResponse)
def entrypoint_list(sid: str, q: str='', component_id: str='', cursor: int=Query(0,ge=0), limit: int=Query(40,ge=1,le=100)):
    try:
        return entrypoints(snapshot(sid),q,component_id,cursor,limit)
    except KeyError:
        error('NOT_FOUND','组件不属于当前快照',404)


@app.get('/api/v1/snapshots/{sid}/flows/trace', response_model=FlowTrace)
def flow_trace(sid: str, entry_node_id: str, depth: int=Query(4,ge=1,le=8), node_limit: int=Query(60,ge=2,le=120)):
    try:
        return trace_flow(snapshot(sid),entry_node_id,depth,node_limit)
    except KeyError:
        error('NOT_FOUND','入口不属于当前快照',404)
    except ValueError as exc:
        error('INVALID_ENTRY',str(exc),422)


@app.get('/api/v1/snapshots/{sid}/related', response_model=RelatedResources)
def related(sid: str, node_id: str='', evidence_id: str='', slug: str='', cursor: int=Query(0,ge=0), limit: int=Query(40,ge=1,le=100)):
    if sum(bool(v) for v in (node_id,evidence_id,slug))!=1:
        error('INVALID_SELECTION','请选择一个节点、证据或章节',422)
    s=snapshot(sid)
    if evidence_id and evidence_id not in s['evidence']:
        s['evidence'][evidence_id]=evidence_detail(sid,evidence_id)
    try:
        return related_resources(s,node_id,evidence_id,slug,cursor,limit)
    except KeyError as exc:
        error('NOT_FOUND',str(exc),404)


@app.get('/api/v1/snapshots/{sid}/wiki/catalog', response_model=list[CatalogItem])
def wiki_catalog(sid: str):
    return project_catalog(snapshot(sid))


@app.get('/api/v1/snapshots/{sid}/wiki/pages/{slug}', response_model=WikiPage)
def wiki_page(sid: str, slug: str):
    current=snapshot(sid)
    item = next((p for p in current['pages'] if p['slug']==slug), None)
    if not item:
        error('NOT_FOUND', '章节不存在', 404)
    return {**item,'snapshot_id':sid,'commit_sha':current['commit_sha'],'graph_revision':current['graph_revision'],
            'kind':next(p['kind'] for p in project_catalog(current) if p['slug']==slug),
            'related_nodes':related_resources(current,slug=slug,limit=20)['nodes'],
            'related_total':related_resources(current,slug=slug,limit=1)['total_nodes'],
            'evidence_ids': list(dict.fromkeys(re.findall(r'evidence:(ev_[a-z0-9]+)', item['markdown'])))}


@app.post('/api/v1/snapshots/{sid}/questions')
def question(sid: str, data: QuestionInput):
    s = snapshot(sid)
    try:
        selected = settings_for_model(Settings.load(), data.model)
    except ValueError as exc:
        error('MODEL_NOT_ALLOWED', str(exc))
    if s.get('retrieval'):
        try:
            selected.validate()
            result=answer_question(s,store,selected,data.question)
        except (ValueError,ModelError,EvidenceError) as exc:
            error('ANSWER_FAILED',str(exc),502)
        qid='q_'+uuid.uuid4().hex[:16]
        result.update(id=qid,question_id=qid,snapshot_id=sid,question=data.question,created_at=now())
        result['model'] = dict(id=selected.llm_model, provider=selected.llm_provider) if selected.llm_provider != 'none' else None
        store.put('answers',result)
        return result
    if data.model:
        error('MODEL_REQUIRES_INDEX', '当前快照尚未建立问答索引，请重新分析仓库后使用模型问答', 409)
    aliases = {'检索': 'rag retriev search', '索引': 'index embed', '文档': 'wiki document', '架构': 'main app route', '入口': 'main app route', '流程': 'pipeline task', '引用': 'citation snippet', '解析': 'parser analyze', '模型': 'model provider', '更新': 'incremental update', '图谱': 'graph'}
    query = data.question.lower()
    expanded = query + ' ' + ' '.join(v for k,v in aliases.items() if k in query)
    words = re.findall(r'[a-z_][a-z_0-9]{1,}', expanded)
    scored = []
    for node in s['nodes']:
        if node['kind']=='module':
            continue
        name, path = node['name'].lower(), node['file_path'].lower()
        score = sum((6 if w in name else 2 if w in path else 0) for w in words)
        if score:
            scored.append((score, node))
    hits = [n for _,n in sorted(scored, key=lambda p:-p[0])[:6]]
    return dict(question_id='q_'+uuid.uuid4().hex[:10], snapshot_id=sid, mode='keyword_retrieval', answer=f'在当前快照中找到 {len(hits)} 个相关实现入口。可以打开下列源码核对行为。' if hits else '当前关键词未匹配到源码。请尝试函数名、路径，或“检索”“文档”“解析”等关键词。', claims=[dict(text=f'{n["name"]} 定义于 {n["file_path"]}', status='source_verified', evidence_ids=n['evidence_ids'], node_id=n['id']) for n in hits], warnings=['当前为本地关键词检索，尚未启用 LLM 或向量检索；这些结果不构成设计原因或完整执行链的证明。'])


@app.get('/api/v1/repos/{rid}/compare')
def compare(rid: str, from_snapshot: str=Query(alias='from'), to_snapshot: str=Query(alias='to')):
    a,b = snapshot(from_snapshot), snapshot(to_snapshot)
    if a['repo_id'] != rid or b['repo_id'] != rid:
        error('SNAPSHOT_CONFLICT', '只能比较同一仓库的快照', 409)
    return compare_snapshots(a, b, get_repo(rid)['path'])


@app.get('/api/v1/snapshots/{sid}/exports')
def export(sid: str):
    s = snapshot(sid)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('manifest.json', json.dumps(s['manifest'], ensure_ascii=False, indent=2))
        archive.writestr('graph.json', json.dumps(dict(snapshot_id=sid, nodes=s['nodes'], edges=s['edges']), ensure_ascii=False))
        archive.writestr('evidence.json', json.dumps(s['evidence'], ensure_ascii=False))
        for name in ['flows','explanations','catalog','incremental','retrieval','system_model']:
            if name in s:archive.writestr(name+'.json',json.dumps(s[name],ensure_ascii=False,indent=2))
        for page in s['pages']:
            def source_link(match):
                evidence = s['evidence'].get(match.group(1))
                if not evidence:
                    return match.group(0)
                return f'sources/{evidence["file_path"]}#L{evidence["range"]["start_line"]}'
            markdown = re.sub(r'evidence:(ev_[a-z0-9]+)', source_link, page['markdown'])
            archive.writestr(page['slug']+'.md', f'> Snapshot: {sid} · Commit: {s["commit_sha"]}\n\n'+markdown)
        for path, content in s['sources'].items():
            archive.writestr('sources/'+path, content)
        modules = [n for n in s['nodes'] if n['kind']=='module']
        ids = {n['id']: 'n'+str(i) for i,n in enumerate(modules)}
        mermaid = ['flowchart LR']+[f'  {ids[n["id"]]}["{n["name"]}"]' for n in modules]
        mermaid += [f'  {ids[e["source_id"]]} -->|imports| {ids[e["target_id"]]}' for e in s['edges'] if e['kind']=='imports' and e['source_id'] in ids and e['target_id'] in ids]
        archive.writestr('architecture.mmd', '\n'.join(mermaid))
    return Response(buffer.getvalue(), media_type='application/zip', headers={'Content-Disposition': f'attachment; filename="repo-intelligence-{s["commit_sha"][:8]}.zip"'})

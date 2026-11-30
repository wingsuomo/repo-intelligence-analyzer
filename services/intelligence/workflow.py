"""OpenDeepWiki Catalog → Document port, DW Codemap, and atomic artifacts.

Source reads are scoped to committed blobs. The model cannot run code or write
documents itself. Each completed chapter is validated and checkpointed before
the next; publication happens only after a whole-snapshot consistency check.
"""
import fnmatch
import hashlib
import json
import re
from collections import Counter,defaultdict
from copy import deepcopy

from . import prompts
from .evidence import EvidenceError,add_evidence,ground_snippet,validate_claims,validate_snapshot
from .providers import Generator,ModelError
from .retrieval import build_index,load_index
from .explorer import build_system_model, architecture_context, entrypoints, trace_flow, EXPLORER_VERSION


def incremental_plan(current,previous):
    old=(previous or {}).get('sources',{});new=current['sources']
    changed={p for p in old.keys()|new.keys() if old.get(p)!=new.get(p)}
    affected=set(changed)
    dependents=defaultdict(set)
    for snap in [previous or {},current]:
        nodes={n['id']:n for n in snap.get('nodes',[])}
        for edge in snap.get('edges',[]):
            if edge['kind'] not in {'calls','imports','inherits'}:continue
            a,b=nodes.get(edge['source_id']),nodes.get(edge['target_id'])
            if a and b and a['kind']!='module' and b['kind']!='module':
                dependents[b['file_path']].add(a['file_path'])
    frontier=list(changed)
    while frontier:
        path=frontier.pop()
        for dependent in dependents[path]-affected:
            affected.add(dependent);frontier.append(dependent)
    files=current['analysis']['files']
    changes=[dict(path=p,change='added' if p not in old else 'removed' if p not in new else 'modified',
                  level=files.get(p,{}).get('change_level','REMOVED')) for p in sorted(changed)]
    return dict(from_snapshot=(previous or {}).get('id'),changes=changes,affected_files=sorted(affected),
                reused_files=current['analysis']['stats']['reused_files'],
                recomputed_files=current['analysis']['stats']['parsed_files'],reused_chapters=[],regenerated_chapters=[])


class SourceTools:
    """Port of DocumentSourceToolBudget + GitTool's bounded read contract."""
    def __init__(self,snapshot,index,max_calls=9,max_chars=24000,check=lambda:None):
        self.snapshot,self.index=snapshot,index
        self.max_calls,self.max_chars,self.check=max_calls,max_chars,check
        self.calls,self.characters=0,0
        self.allowed=set();self.paths=set();self.audit=[]
        self.exchanges=[]

    def seed(self,pack):
        self.allowed.update(pack['evidence_ids']);self.paths.update(c['path'] for c in pack['chunks'])
        self.characters+=pack.get('characters',0)
        return pack

    def call(self,request):
        self.check()
        if self.calls>=self.max_calls or self.characters>=self.max_chars:
            return {'error':'source tool budget exhausted; finish with current evidence'}
        self.calls+=1
        if not isinstance(request,dict):return {'error':'invalid tool request'}
        name=request.get('name');s=self.snapshot;remaining=self.max_chars-self.characters
        try:
            if name=='read':
                path=request.get('path','');text=s['sources'].get(path)
                if text is None:raise EvidenceError('文件不属于当前快照')
                lines=text.splitlines() or [''];start=int(request.get('start_line',1))
                end=min(len(lines),start+max(1,min(240,int(request.get('limit',80))))-1)
                content='\n'.join(lines[start-1:end])
                while end>start and len(content)>min(6000,remaining):
                    end-=1;content='\n'.join(lines[start-1:end])
                if len(content)>remaining:raise EvidenceError('单行超过剩余预算，请使用 search')
                eid=add_evidence(s,path,start,end,'opendeepwiki_source_tool')
                self.allowed.add(eid);self.paths.add(path)
                result=dict(file_path=path,start_line=start,end_line=end,text=content,evidence_id=eid)
            elif name=='search':
                result=self.index.search(str(request.get('query',''))[:1000],limit=6,max_chars=min(9000,remaining))
                self.allowed.update(result['evidence_ids']);self.paths.update(c['path'] for c in result['chunks'])
            elif name=='list':
                paths=[p for p in s['sources'] if fnmatch.fnmatch(p,str(request.get('pattern','*')))]
                result={'paths':paths[:20],'truncated':len(paths)>20}
            elif name=='grep':
                query=str(request.get('query',''))[:200]
                if not query:raise EvidenceError('grep 必须提供字面文本')
                matches=[]
                for path,text in s['sources'].items():
                    for line_no,line in enumerate(text.splitlines(),1):
                        if query.lower() in line.lower():
                            eid=add_evidence(s,path,line_no,line_no,'opendeepwiki_grep')
                            self.allowed.add(eid);self.paths.add(path)
                            matches.append(dict(path=path,line=line_no,text=line[:500],evidence_id=eid))
                            if len(matches)>=12:break
                    if len(matches)>=12:break
                result={'matches':matches,'truncated':len(matches)==12}
            elif name=='graph':
                result=trace_flow(s, str(request.get('entry_node_id', '')), max_depth=2, node_limit=18)
                refs={eid for edge in result['edges'] for eid in edge['evidence_ids']}
                refs.update(result['entry']['evidence_ids'])
                self.allowed.update(refs);self.paths.update(s['evidence'][eid]['file_path'] for eid in refs)
                result={'entry':result['entry']['name'], 'nodes':[{'id':n['id'],'name':n['name'],'path':n['file_path']} for n in result['nodes']],
                        'edges':result['edges'], 'boundaries':result['boundaries'], 'truncated':result['truncated']}
            else:raise EvidenceError('不允许的源码工具')
        except (EvidenceError,ValueError,TypeError,KeyError) as exc:
            result={'error':str(exc)}
        self.characters+=len(json.dumps(result,ensure_ascii=False))
        self.audit.append({'name':name,'arguments':request,'characters':self.characters,'error':result.get('error')})
        return result


def execute(model,system,context,tools,rounds):
    exchanges=tools.exchanges
    for turn in range(rounds+1):
        value=model.complete(system,{**context,'budget':{'rounds_remaining':rounds-turn,
                              'source_calls_remaining':max(0,tools.max_calls-tools.calls),
                              'max_tools_per_round':4},'tool_exchanges':exchanges})
        if 'tools' not in value:return value
        requests=value['tools']
        if turn>=rounds:raise ModelError('模型超出源码工具轮数预算，未生成最终结果')
        if not isinstance(requests,list) or not 1<=len(requests)<=4 or any(not isinstance(r,dict) for r in requests):
            # Rejected batches consume a model round, execute no source tools,
            # and get explicit feedback within the original bounded budget.
            exchanges.append({'requests':[], 'rejected':True, 'results':[{
                'error':'tools 必须是包含 1 至 4 个请求对象的数组；最终结果必须省略 tools。此次未执行任何工具。',
                'received_type':type(requests).__name__,
                'received_count':len(requests) if isinstance(requests,list) else None}]})
            continue
        exchanges.append({'requests':requests,'results':[tools.call(r) for r in requests]})
    raise ModelError('没有最终结果')


def execute_validated(model,system,context,tools,rounds,validate,repair_attempts=1,on_rejected=None):
    """Bounded repairs; validation errors never become published content."""
    context=dict(context)
    for attempt in range(repair_attempts+1):
        result=execute(model,system,context,tools,rounds)
        try:return result,validate(result)
        except EvidenceError as exc:
            if on_rejected:on_rejected(result,str(exc))
            if attempt==repair_attempts:raise
            context.update(rejected_output=result,validation_error=str(exc),
                           allowed_evidence_ids=sorted(tools.allowed))
    raise EvidenceError('模型修正仍未通过校验')


def static_flows(snapshot):
    nodes={n['id']:n for n in snapshot['nodes']}
    outgoing=defaultdict(list)
    for edge in snapshot['edges']:
        if edge['kind']=='calls':outgoing[edge['source_id']].append(edge)
    ranked=sorted(outgoing,key=lambda n:(bool(re.search(r'(^|/)(tests?|__tests__)(/|$)|(^|/)test_',nodes[n]['file_path'])),-len(outgoing[n])))
    result=[]
    for nid in ranked[:12]:
        steps=[];seen={nid};queue=[(nid,0)]
        while queue and len(steps)<12:
            current,depth=queue.pop(0)
            if depth>=3:continue
            for edge in outgoing[current]:
                steps.append(dict(edge=edge,source=nodes[current],target=nodes[edge['target_id']],depth=depth))
                if edge['target_id'] not in seen:
                    seen.add(edge['target_id']);queue.append((edge['target_id'],depth+1))
        result.append(dict(id=nid,name=nodes[nid]['name'],entry=nodes[nid],flow_kind='static_candidate',steps=steps[:12],
                           truncated=bool(queue) or len(steps)>12,description='根据作用域与导入绑定解析的静态调用候选；不代表运行时执行顺序。'))
    return result


def validate_catalog(value,snapshot,max_chapters):
    chapters=value.get('chapters',[])
    if not isinstance(chapters,list) or not 4<=len(chapters)<=max_chapters:
        raise EvidenceError('目录章节数量超出配置范围')
    kinds=set();slugs=set()
    for chapter in chapters:
        slug=chapter.get('slug','');kind=chapter.get('kind')
        if not isinstance(slug,str) or not re.fullmatch(r'[a-z][a-z0-9-]{0,69}',slug) or slug in slugs:
            raise EvidenceError('目录 slug 无效或重复')
        if kind not in {'overview','architecture','flow','mechanism'}:raise EvidenceError('章节类型无效')
        if not all(isinstance(chapter.get(k),str) and chapter[k].strip() for k in ['title','query']):
            raise EvidenceError('目录缺少标题或问题')
        paths=chapter.get('paths',[])
        if not isinstance(paths,list) or not paths or any(not isinstance(p,str) or p not in snapshot['sources'] for p in paths):
            invalid=[p for p in paths if not isinstance(p,str) or p not in snapshot['sources']] if isinstance(paths,list) else paths
            raise EvidenceError('目录引用未知源码路径：'+str(invalid)[:500])
        slugs.add(slug);kinds.add(kind)
    if kinds!={'overview','architecture','flow','mechanism'}:raise EvidenceError('目录未覆盖概览、架构、流程和机制')
    return chapters


def ground_flow(value,snapshot,tools):
    steps=value.get('steps',[])
    if not isinstance(steps,list) or not 2<=len(steps)<=8:raise EvidenceError('业务流程步数必须为 2 到 8')
    grounded=[]
    for i,step in enumerate(steps):
        if step.get('file_path') not in tools.paths:raise EvidenceError('流程引用了未读取的文件')
        eid=ground_snippet(snapshot,step.get('file_path'),step.get('snippet'))
        if step.get('kind') not in {'step','branch','result'}:raise EvidenceError('流程步骤类型无效')
        if not all(isinstance(step.get(k),str) and step[k].strip() for k in ['label','detail']):raise EvidenceError('流程步骤缺少说明')
        successors=step.get('next',[])
        if not isinstance(successors,list) or any(type(n)!=int or not 0<=n<len(steps) or n==i for n in successors):
            raise EvidenceError('流程后继引用无效')
        if step['kind']=='branch' and len(set(successors))<2:raise EvidenceError('条件分支必须至少有两个后继；终止结果应标为 result')
        grounded.append(dict(index=i,label=step['label'][:120],detail=step['detail'][:1500],kind=step['kind'],
                             next=successors,evidence_id=eid,status='inferred'))
    seen={0};queue=[0]
    while queue:
        for nxt in grounded[queue.pop()]['next']:
            if nxt not in seen:seen.add(nxt);queue.append(nxt)
    if len(seen)!=len(grounded):raise EvidenceError('存在无法从第 0 步到达的独立步骤；请只描述一个连通流程')
    return grounded


def render_page(chapter,claims,limitations):
    lines=['# '+chapter['title'],'','> 基于当前 Commit 的模型解释；引用已定位，行为推断仍需审阅。','']
    for claim in claims:
        lines.extend([claim['text'],'', ' '.join(f'[源码 {i+1}](evidence:{eid})' for i,eid in enumerate(claim['evidence_ids'])),''])
    if limitations:lines+=['## 已知边界','']+['- '+str(x) for x in limitations[:8]]
    return dict(slug=chapter['slug'],title=chapter['title'],kind=chapter['kind'],markdown='\n'.join(lines),mode='model_generated',
                evidence_ids=list(dict.fromkeys(eid for c in claims for eid in c['evidence_ids'])))


def rebase_artifact(artifact,previous,snapshot):
    artifact=deepcopy(artifact);mapping={}
    serialized=json.dumps(artifact,ensure_ascii=False)
    for eid in set(re.findall(r'ev_[a-z0-9]+',serialized)):
        old=previous['evidence'].get(eid)
        if not old or old['file_path'] not in snapshot['sources']:
            raise EvidenceError('无法重用旧章节引用')
        new_id=add_evidence(snapshot,old['file_path'],old['range']['start_line'],old['range']['end_line'],old['method'])
        if snapshot['evidence'][new_id]['content_hash']!=old['content_hash']:
            raise EvidenceError('旧章节引用内容已改变')
        mapping[eid]=new_id
    for old,new in mapping.items():serialized=serialized.replace(old,new)
    return json.loads(serialized)


def attach_provenance(snapshot):
    common={key:snapshot[key] for key in ['commit_sha','graph_revision','parser_version']}
    common['snapshot_id']=snapshot['id']
    for group in ['explanations','artifacts','flows','pages']:
        for artifact in snapshot.get(group,[]):
            artifact.update(common)
            digest=hashlib.sha256(json.dumps({k:v for k,v in artifact.items() if k not in {'id','content_hash'}},ensure_ascii=False,sort_keys=True).encode()).hexdigest()
            artifact['content_hash']=digest
            if group=='artifacts':artifact['id']='artifact_'+digest[:20]
    snapshot['manifest']['upstreams']=[
        {'name':'Understand-Anything','commit':'17550efd7f70c9af683ce2b4bf0bd71f42593500','integration':'core package + AST adapter'},
        {'name':'deepwiki-open','commit':'f216676fa37042c04eba3ccef56098d011670913','integration':'original line tracker + snippet locator; RAG/Codemap workflow port'},
        {'name':'OpenDeepWiki','commit':'7aa53b8427994da27d0bc44e35553f47fec83a33','integration':'Catalog/Document, bounded source tools and checkpoint workflow port'},
    ]


def generate_snapshot(snapshot,store,settings,job_id,stage,check,previous=None,model=None):
    settings.validate();model=model or Generator(settings,check)
    context={'snapshot_id':snapshot['id'],'configuration_id':settings.identity()}
    saved_context=store.checkpoint(job_id,'intelligence_context')
    if saved_context and saved_context!=context:
        raise ValueError('检查点不属于当前快照或配置，请使用新任务 ID')
    store.checkpoint(job_id,'intelligence_context',context)
    stage('INDEXING');index=build_index(snapshot,store,settings,check,stage)
    snapshot['incremental']=incremental_plan(snapshot,previous)
    snapshot['flows']=static_flows(snapshot)
    snapshot['explanations']=[]
    snapshot['manifest'].update(models=settings.public(),configuration_id=settings.identity(),
                                llm_enabled=settings.llm_provider!='none',embedding_enabled=settings.embedding_provider!='none',
                                retrieval=snapshot['retrieval'],workflow_version='fusion-0.4.1',explorer_version=EXPLORER_VERSION)
    if settings.llm_provider=='none':
        snapshot['manifest']['analysis_mode']='structural'
        attach_provenance(snapshot)
        snapshot['manifest'].update(validate_snapshot(snapshot));return snapshot
    stage('ARCHITECTURE')
    saved_architecture=store.checkpoint(job_id,'system_model')
    if saved_architecture:
        snapshot['evidence'].update(saved_architecture['evidence'])
        snapshot['system_model']=saved_architecture['model']
    else:
        tools=SourceTools(snapshot,index,max_calls=24,max_chars=65000,check=check)
        pack=tools.seed(architecture_context(snapshot))
        architecture_input={
            'repository':{'name':snapshot.get('purpose',''),'files':list(snapshot['sources']),
                          'languages':snapshot['languages'],'heuristic_layers':snapshot['architecture_layers']},
            'entry_candidates':entrypoints(snapshot,limit=60)['items'],'evidence_pack':pack}
        draft=store.checkpoint(job_id,'architecture_draft')
        if draft:
            snapshot['evidence'].update(draft['evidence'])
            tools.allowed.update(draft['evidence'])
            tools.paths.update(e['file_path'] for e in draft['evidence'].values())
            tools.exchanges=draft['exchanges'];tools.audit=draft['audit']
            tools.calls=draft['calls'];tools.characters=draft['characters']
            architecture_input.update(rejected_output=draft['value'],validation_error=draft['error'],
                                      allowed_evidence_ids=sorted(tools.allowed))

        def save_architecture_draft(value,message):
            store.checkpoint(job_id,'architecture_draft',dict(value=value,error=message,
                evidence={e:snapshot['evidence'][e] for e in tools.allowed},exchanges=tools.exchanges,
                audit=tools.audit,calls=tools.calls,characters=tools.characters))

        _,system_model=execute_validated(model,prompts.ARCHITECTURE,architecture_input,
            tools,max(5,settings.max_tool_rounds),lambda value:build_system_model(value,snapshot,tools.allowed),
            repair_attempts=3,on_rejected=save_architecture_draft)
        snapshot['system_model']=system_model
        refs={e for n in system_model['nodes']+system_model['edges'] for e in n['evidence_ids']}
        store.checkpoint(job_id,'system_model',{'model':system_model,'evidence':{e:snapshot['evidence'][e] for e in refs}})
    stage('CATALOG')
    cached=store.checkpoint(job_id,'catalog')
    prior_compatible=bool(previous and previous['manifest'].get('configuration_id')==settings.identity()
                          and previous['parser_version']==snapshot['parser_version'])
    changed=snapshot['incremental']['changes'];affected=set(snapshot['incremental']['affected_files'])
    can_reuse_catalog=prior_compatible and previous.get('catalog') and not any(c['change']!='modified' or c['level']=='STRUCTURAL' for c in changed)
    if cached:
        catalog=cached['catalog']
    elif can_reuse_catalog:
        catalog=previous['catalog']
    else:
        tools=SourceTools(snapshot,index,check=check)
        pack=tools.seed(index.search('README project purpose architecture entry main pipeline workflow 系统架构 项目用途',limit=8))
        result,chapters=execute_validated(model,prompts.CATALOG,{'max_chapters':settings.max_chapters,
            'repository':{'commit':snapshot['commit_sha'],'files':list(snapshot['sources'])[:1500],
                          'inventory_truncated':len(snapshot['sources'])>1500,'languages':snapshot['languages'],
                          'layers':snapshot['architecture_layers'],
                          'components':[{'name':n['name'],'summary':n['summary']} for n in snapshot['system_model']['nodes']]},'evidence_pack':pack},tools,settings.max_tool_rounds,
                          lambda value:validate_catalog(value,snapshot,settings.max_chapters))
        catalog={'chapters':chapters,'limitations':result.get('limitations',[]),'tool_audit':tools.audit}
    validate_catalog(catalog,snapshot,settings.max_chapters)
    store.checkpoint(job_id,'catalog',{'catalog':catalog})
    snapshot['catalog']=catalog;snapshot['pages']=[]
    artifacts=[];old_artifacts={a['slug']:a for a in (previous or {}).get('artifacts',[])}
    for number,chapter in enumerate(catalog['chapters']):
        check();stage('DOCUMENTING',number,len(catalog['chapters']))
        name='chapter:'+chapter['slug'];saved=store.checkpoint(job_id,name)
        old=old_artifacts.get(chapter['slug']);artifact=None
        if saved:
            snapshot['evidence'].update(saved['evidence']);artifact=saved['artifact']
        elif prior_compatible and old and old['chapter']==chapter and not (set(old['dependencies'])&affected) and not (changed and chapter['kind'] in {'overview','architecture'}):
            artifact=rebase_artifact(old,previous,snapshot)
            artifact['reused_from']=previous['id'];snapshot['incremental']['reused_chapters'].append(chapter['slug'])
        if artifact is None:
            tools=SourceTools(snapshot,index,check=check)
            pack=tools.seed(index.search(chapter['query'],limit=9,paths=chapter['paths']))
            # Perform a bounded source read before writing, as in ODW's Gather
            # phase; the model can request additional specific excerpts.
            initial=tools.call({'name':'read','path':chapter['paths'][0],'limit':80})
            result,claims=execute_validated(model,prompts.DOCUMENT,{'chapter':chapter,'evidence_pack':pack,'source_excerpt':initial},
                tools,settings.max_tool_rounds,lambda value:validate_claims(snapshot,value.get('claims'),tools.allowed))
            if len(claims)<3:raise EvidenceError('章节不足三条有依据的解释')
            limitations=[str(x)[:500] for x in result.get('limitations',[])[:8]]
            page=render_page(chapter,claims,limitations)
            artifact=dict(slug=chapter['slug'],chapter=chapter,page=page,claims=claims,dependencies=sorted(tools.paths),
                          limitations=limitations,tool_audit=tools.audit,budget={'calls':tools.calls,'characters':tools.characters},
                          provider=settings.llm_provider,model=settings.llm_model)
            snapshot['incremental']['regenerated_chapters'].append(chapter['slug'])
        refs={e for c in artifact['claims'] for e in c['evidence_ids']}
        validate_claims(snapshot,artifact['claims'],refs)
        store.checkpoint(job_id,name,{'artifact':artifact,'evidence':{e:snapshot['evidence'][e] for e in refs}})
        artifacts.append(artifact);snapshot['pages'].append(artifact['page'])
        snapshot['explanations'].append(dict(id='explanation_'+chapter['slug'],kind=chapter['kind'],
                 title=chapter['title'],claims=artifact['claims'],limitations=artifact['limitations'],status='inferred'))
    snapshot['artifacts']=artifacts
    overview=next(a for a in artifacts if a['chapter']['kind']=='overview')
    snapshot['purpose']=overview['claims'][0]['text']
    stage('FLOWING')
    flow_chapter=next(a for a in artifacts if a['chapter']['kind']=='flow')
    saved=store.checkpoint(job_id,'codemap')
    previous_flow=next((f for f in (previous or {}).get('flows',[]) if f['flow_kind']=='business_flow'),None)
    if saved:
        snapshot['evidence'].update(saved['evidence']);flow=saved['flow']
    elif prior_compatible and previous_flow and flow_chapter['slug'] in snapshot['incremental']['reused_chapters'] and not (set(previous_flow.get('dependencies',[]))&affected):
        flow=rebase_artifact(previous_flow,previous,snapshot)
        flow.update(id='flow_'+snapshot['id'],reused_from=previous['id'])
    else:
        tools=SourceTools(snapshot,index,check=check)
        pack=tools.seed(index.search(flow_chapter['chapter']['query'],limit=8,paths=flow_chapter['dependencies']))
        candidates=sorted(snapshot['flows'],key=lambda f:f['entry']['file_path'] not in flow_chapter['dependencies'])
        skeleton=[{'entry':f['entry']['name'],'file':f['entry']['file_path'],
                   'calls':[{'from':step['source']['name'],'to':step['target']['name'],'path':step['target']['file_path'],
                             'status':step['edge']['status']} for step in f['steps']]} for f in candidates[:3]]
        context={'flow_skeleton':skeleton,'chapter':flow_chapter['chapter'],'evidence_pack':pack}
        value,grounded=execute_validated(model,prompts.FLOW,context,tools,settings.max_tool_rounds,
                                        lambda value:ground_flow(value,snapshot,tools))
        flow=dict(id='flow_'+snapshot['id'],name=str(value.get('name','业务流程'))[:120],flow_kind='business_flow',
                  description=str(value.get('description',''))[:500],narrative_steps=grounded,steps=[],
                  entry=None,truncated=False,limitations=value.get('limitations',[]),status='inferred',runtime_verified=False,
                  dependencies=sorted(tools.paths))
        store.checkpoint(job_id,'codemap',{'flow':flow,'evidence':{s['evidence_id']:snapshot['evidence'][s['evidence_id']] for s in grounded}})
    snapshot['flows'].insert(0,flow)
    snapshot['manifest'].update(analysis_mode='model_grounded',model_calls=model.calls,catalog_limitations=catalog.get('limitations',[]))
    attach_provenance(snapshot)
    stage('VALIDATING');snapshot['manifest'].update(validate_snapshot(snapshot))
    return snapshot


def answer_question(snapshot,store,settings,question,model=None):
    index=load_index(snapshot,store,settings)
    tools=SourceTools(snapshot,index,max_calls=5,max_chars=22000)
    model=model or Generator(settings)
    query_plan=plan_query(model,question) if settings.llm_provider!='none' else {'search_query':question,'intent':'mixed'}
    pack=tools.seed(index.search(question,limit=9,expanded_query=query_plan['search_query'],intent=query_plan['intent']))
    if not pack['chunks']:
        return dict(mode='hybrid_retrieval',answer='当前快照未检索到相关证据。',claims=[],warnings=['请补充符号名或描述具体行为。'],evidence_pack=pack)
    if settings.llm_provider=='none':
        claims=[{'text':c['path']+' 中的源码片段','evidence_ids':[c['evidence_id']],'status':'source_verified'} for c in pack['chunks']]
        return dict(mode=pack['mode'],answer='已检索到相关源码，请打开引用核对。',claims=claims,warnings=['未配置生成模型。'],evidence_pack=pack)
    result,claims=execute_validated(model,prompts.ANSWER,{'question':question,'evidence_pack':pack},tools,settings.max_tool_rounds,
                                   lambda value:validate_claims(snapshot,value['claims'],tools.allowed) if value.get('claims') else [])
    refs={e for c in claims for e in c['evidence_ids']}
    # Question-only tool evidence is stored with the answer, never written into
    # an already-published immutable snapshot.
    return dict(mode='model_grounded',answer='\n\n'.join(c['text'] for c in claims) if claims else '当前证据不足以回答这个问题。',
                claims=claims,warnings=[str(x) for x in result.get('limitations',[])],evidence_pack=pack,
                evidence={e:snapshot['evidence'][e] for e in refs},model_calls=model.calls,tool_audit=tools.audit)


def plan_query(model,question):
    value=model.complete(prompts.RETRIEVAL_QUERY,{'question':question})
    query=value.get('search_query');intent=value.get('intent')
    if not isinstance(query,str) or not query.strip() or len(query)>1000 or intent not in {'implementation','documentation','configuration'}:
        raise ModelError('查询规划结果格式无效')
    return {'search_query':query,'intent':intent}

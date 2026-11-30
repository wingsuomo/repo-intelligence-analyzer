import hashlib
import re

from ._dw_original import _locate_snippet


class EvidenceError(ValueError):
    pass


def add_evidence(snapshot,path,start,end,method='retrieval_chunk'):
    if path not in snapshot['sources']:
        raise EvidenceError('引用文件不在当前快照中')
    lines=snapshot['sources'][path].splitlines() or ['']
    if not 1<=start<=end<=len(lines):
        raise EvidenceError('引用行范围超出当前快照')
    content='\n'.join(lines[start-1:end])
    digest=hashlib.sha256(content.encode()).hexdigest()
    eid='ev_'+hashlib.sha256(f'{snapshot["id"]}\0{path}\0{start}\0{end}\0{method}'.encode()).hexdigest()[:20]
    snapshot['evidence'][eid]=dict(id=eid,snapshot_id=snapshot['id'],file_path=path,
         range={'start_line':start,'end_line':end},content_hash=digest,method=method,verification='source_located')
    return eid


def ground_snippet(snapshot,path,snippet):
    text=snapshot['sources'].get(path)
    if text is None or not isinstance(snippet,str) or not snippet.strip():
        raise EvidenceError('引用缺少文件或原文片段')
    bounds=_locate_snippet(text,snippet)
    # DW's fallback anchors just the first line. Require the complete text;
    # otherwise a real first line followed by invented code would be accepted.
    exact=snippet.strip('\n')
    if not bounds or exact not in text:
        raise EvidenceError('引用片段未完整匹配源码')
    if text.count(exact)>1:
        raise EvidenceError('引用片段在文件中不唯一，请补充相邻源码')
    return add_evidence(snapshot,path,*bounds,method='deepwiki_snippet_grounding')


def validate_claims(snapshot,claims,allowed):
    if not isinstance(claims,list) or not claims:
        raise EvidenceError('生成内容缺少带证据的结论')
    result=[]
    for claim in claims:
        if not isinstance(claim,dict) or not isinstance(claim.get('text'),str) or not claim['text'].strip():
            raise EvidenceError('结论格式无效')
        refs=claim.get('evidence_ids',[])
        if not isinstance(refs,list) or not refs or any(not isinstance(e,str) or e not in allowed or e not in snapshot['evidence'] for e in refs):
            raise EvidenceError('结论引用了未提供或不存在的证据')
        # Locating a quote proves its source, not the model's interpretation.
        result.append({'text':claim['text'].strip()[:3000],'evidence_ids':list(dict.fromkeys(refs)),
                       'status':'inferred','verification':'source_located','reason':'model_interpretation'})
    return result


def validate_snapshot(snapshot):
    sid=snapshot['id'];evidence=snapshot['evidence'];nodes={n['id'] for n in snapshot['nodes']}
    for item in evidence.values():
        if item['snapshot_id']!=sid or item['file_path'] not in snapshot['sources']:
            raise EvidenceError('跨快照或未知文件引用')
        lines=snapshot['sources'][item['file_path']].splitlines() or ['']
        start,end=item['range']['start_line'],item['range']['end_line']
        if not 1<=start<=end<=len(lines) or hashlib.sha256('\n'.join(lines[start-1:end]).encode()).hexdigest()!=item['content_hash']:
            raise EvidenceError('引用源码哈希或范围不一致')
    for item in snapshot['nodes']+snapshot['edges']+snapshot.get('architecture_layers',[]):
        if any(e not in evidence for e in item.get('evidence_ids',[])):
            raise EvidenceError('结构引用不存在')
        if 'source_id' in item and (item['source_id'] not in nodes or item['target_id'] not in nodes):
            raise EvidenceError('存在悬空关系')
    for page in snapshot['pages']:
        refs=set(re.findall(r'evidence:(ev_[a-z0-9]+)',page['markdown']))
        if refs!=set(page['evidence_ids']) or not refs<=evidence.keys():
            raise EvidenceError('Wiki 引用不完整')
    for group in ['pages','artifacts','explanations','flows']:
        for item in snapshot.get(group,[]):
            if item.get('snapshot_id',sid)!=sid or item.get('commit_sha',snapshot['commit_sha'])!=snapshot['commit_sha']:
                raise EvidenceError('产物版本与快照不一致')
    for explanation in snapshot.get('explanations',[]):
        validate_claims(snapshot,explanation['claims'],set(evidence))
    for flow in snapshot.get('flows',[]):
        for step in flow.get('narrative_steps',[]):
            if step.get('evidence_id') not in evidence:
                raise EvidenceError('流程缺少定位证据')
    system=snapshot.get('system_model')
    if system:
        if system['snapshot_id']!=sid:
            raise EvidenceError('架构不属于当前快照')
        component_ids={n['id'] for n in system['nodes']}
        file_ids={n['id'] for n in snapshot['nodes'] if n['kind']=='file'}
        code_edges={e['id'] for e in snapshot['edges']}
        for node in system['nodes']:
            if node['snapshot_id']!=sid or node['status']!='inferred' or not set(node['member_ids'])<=file_ids:
                raise EvidenceError('架构组件成员或状态无效')
        for edge in system['edges']:
            if edge['source_id'] not in component_ids or edge['target_id'] not in component_ids or edge['status']!='inferred':
                raise EvidenceError('架构关系端点或状态无效')
            if not set(edge.get('underlying_edge_ids',[]))<=code_edges:
                raise EvidenceError('架构聚合关系来源不存在')
        for item in system['nodes']+system['edges']:
            if not item['evidence_ids'] or not set(item['evidence_ids'])<=evidence.keys():
                raise EvidenceError('架构缺少源码证据')
    return {'invalid_source_references':0,'validated_evidence':len(evidence),'validated_pages':len(snapshot['pages'])}

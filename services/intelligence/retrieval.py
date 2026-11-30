"""DW split/embed/persist/search pipeline with lexical and graph fusion.

FAISS IndexFlatIP provides exact cosine retrieval. Each index is bound to a
snapshot and embedding identity; unchanged passage vectors are reused by hash.
"""
import hashlib
import json
import math
import re
from collections import Counter,defaultdict

from ._dw_original import LineTrackingTextSplitter
from .chunks_base import Document
from .evidence import add_evidence
from .providers import Embedder


def tokens(text):
    text=re.sub(r'([a-z0-9])([A-Z])',r'\1 \2',text).lower()
    words=re.findall(r'[a-z][a-z0-9]+|[\u4e00-\u9fff]+',text.replace('_',' '))
    return [token for word in words for token in
            ([word]+[word[i:i+2] for i in range(len(word)-1)] if re.match(r'[\u4e00-\u9fff]',word) else [word])]


def build_index(snapshot,store,settings,check=lambda:None,progress=lambda *a:None):
    embedder=Embedder(settings,store.root/'models')
    existing=store.retrieval_index(snapshot['id'])
    if existing and existing['embedding_identity']==embedder.identity:
        # Resume reconstructs exact chunk evidence into the unpublished snapshot.
        for c in existing['chunks']:
            add_evidence(snapshot,c['path'],c['start_line'],c['end_line'])
        snapshot['retrieval']=existing['summary']
        return HybridIndex(snapshot,existing,embedder,store)
    documents=[Document(path,text,{'file_path':path}) for path,text in snapshot['sources'].items()]
    chunks=[]
    for doc in LineTrackingTextSplitter().call(documents):
        check()
        if 'start_line' not in doc.meta_data:raise ValueError('无法定位分块源码')
        path=doc.meta_data['file_path'];start=doc.meta_data['start_line'];end=doc.meta_data['end_line']
        eid=add_evidence(snapshot,path,start,end)
        # Path is useful for retrieval and part of the cache key: moving a file
        # does not incorrectly reuse a vector containing its previous path.
        passage=path+'\n'+doc.text
        digest=hashlib.sha256(passage.encode()).hexdigest()
        chunks.append(dict(id='chunk_'+hashlib.sha256((snapshot['id']+doc.id).encode()).hexdigest()[:20],
                           snapshot_id=snapshot['id'],commit_sha=snapshot['commit_sha'],
                           path=path,start_line=start,end_line=end,text=doc.text,evidence_id=eid,
                           content_hash=digest,passage=passage))
    vectors=[None]*len(chunks);missing=[];reused=0
    if settings.embedding_provider!='none':
        for i,c in enumerate(chunks):
            vectors[i]=store.cached_vector(embedder.identity,c['content_hash'])
            if vectors[i] is None:missing.append(i)
            else:reused+=1
        for start in range(0,len(missing),24):
            check()
            batch=missing[start:start+24]
            values=embedder.embed([chunks[i]['passage'] for i in batch])
            if len(values)!=len(batch):raise ValueError('Embedding 返回数量不匹配')
            for i,vector in zip(batch,values):
                vectors[i]=vector
                store.cached_vector(embedder.identity,chunks[i]['content_hash'],vector)
            progress('INDEXING',min(start+24,len(missing)),len(missing))
    for c in chunks:c.pop('passage')
    index_path=store.root/'indexes'/(snapshot['id']+'.faiss')
    dimension=0
    if vectors and settings.embedding_provider!='none':
        import faiss
        import numpy as np
        matrix=np.asarray(vectors,dtype='float32')
        if matrix.ndim!=2 or not np.isfinite(matrix).all() or (np.linalg.norm(matrix,axis=1)==0).any():
            raise ValueError('Embedding 包含空向量、非有限值或维度不一致')
        faiss.normalize_L2(matrix);dimension=matrix.shape[1]
        vector_index=faiss.IndexFlatIP(dimension);vector_index.add(matrix)
        index_path.parent.mkdir(parents=True,exist_ok=True)
        temporary=index_path.with_suffix('.tmp')
        faiss.write_index(vector_index,str(temporary));temporary.replace(index_path)
    summary=dict(mode='hybrid' if dimension else 'keyword_graph',chunks=len(chunks),
                 embedding_model=settings.embedding_model,embedding_provider=settings.embedding_provider,
                 dimension=dimension,embedded_chunks=len(missing),reused_embeddings=reused,
                 index_type='FAISS IndexFlatIP' if dimension else 'BM25',
                 splitter='deepwiki-open.LineTrackingTextSplitter',version='dw-lines-0.1.0')
    value=dict(embedding_identity=embedder.identity,summary=summary,chunks=chunks,
               vector_file=index_path.name if dimension else None)
    store.retrieval_index(snapshot['id'],value);snapshot['retrieval']=summary
    return HybridIndex(snapshot,value,embedder,store)


class HybridIndex:
    def __init__(self,snapshot,value,embedder,store):
        self.snapshot,self.value,self.embedder,self.store=snapshot,value,embedder,store
        self.chunks=value['chunks'];self.vector=None
        self.counts=[Counter(tokens(c['path']+' '+c['text'])) for c in self.chunks]
        self.df=Counter(w for counts in self.counts for w in counts)
        self.avg=sum(sum(c.values()) for c in self.counts)/max(1,len(self.counts))
        self.file_chunks=defaultdict(list)
        self.symbols=defaultdict(list)
        for node in snapshot['nodes']:
            if node['kind']=='function' and node['range']['end_line']-node['range']['start_line']<100:
                self.symbols[node['file_path']].append(node)
        for i,c in enumerate(self.chunks):self.file_chunks[c['path']].append(i)
        self.neighbors=defaultdict(set)
        nodes={n['id']:n for n in snapshot['nodes']}
        for edge in snapshot['edges']:
            if edge['kind'] not in {'calls','imports','inherits'}:continue
            a,b=nodes[edge['source_id']],nodes[edge['target_id']]
            if a['kind']=='module' or b['kind']=='module':continue
            self.neighbors[a['file_path']].add(b['file_path']);self.neighbors[b['file_path']].add(a['file_path'])
        if value['vector_file']:
            import faiss
            self.vector=faiss.read_index(str(store.root/'indexes'/value['vector_file']))
            if self.vector.ntotal!=len(self.chunks):raise ValueError('向量索引与快照分块不一致')

    def search(self,query,limit=8,max_chars=14000,paths=None,expanded_query='',intent='mixed'):
        effective_query=expanded_query or query
        words=tokens(effective_query);n=len(self.counts);scores=[]
        for i,counts in enumerate(self.counts):
            length=sum(counts.values());score=0
            for word in words:
                freq=counts[word]
                if freq:
                    idf=math.log(1+(n-self.df[word]+.5)/(self.df[word]+.5))
                    score+=idf*freq*2.2/(freq+1.2*(.25+.75*length/max(1,self.avg)))
            if paths and self.chunks[i]['path'] in paths:score+=3
            if score:scores.append((i,score))
        lexical=[i for i,_ in sorted(scores,key=lambda pair:-pair[1])[:max(40,limit*3)]]
        semantic=[]
        if self.vector is not None:
            import faiss
            import numpy as np
            q=np.asarray(self.embedder.embed([effective_query],query=True),dtype='float32')
            if q.shape!=(1,self.vector.d) or not np.isfinite(q).all() or not np.linalg.norm(q):
                raise ValueError('查询向量不匹配当前快照的 Embedding 模型')
            faiss.normalize_L2(q)
            _,indices=self.vector.search(q,min(n,max(40,limit*3)))
            semantic=[int(i) for i in indices[0] if i>=0]
        ranks=defaultdict(float);channels=defaultdict(set)
        for label,ranking in [('keyword',lexical),('vector',semantic)]:
            for rank,i in enumerate(ranking):ranks[i]+=1/(60+rank);channels[i].add(label)
        if intent=='implementation':
            for i in ranks:
                path=self.chunks[i]['path'].lower()
                code=bool(re.search(r'\.(py|tsx?|jsx?|cs|go|rs|java|cpp|c|rb|php|kt|swift)$',path))
                test=bool(re.search(r'(^|/)(tests?|__tests__)(/|$)|test[_.]|\.test\.',path))
                ranks[i]*=1.3 if code and not test else .9 if code else .6
        seed=sorted(ranks,key=lambda i:-ranks[i])[:4]
        neighbors={p for i in seed for p in self.neighbors[self.chunks[i]['path']]}
        raw=dict(scores)
        for path in sorted(neighbors):
            ids=sorted(self.file_chunks[path],key=lambda i:-raw.get(i,0))[:2]
            for i in ids:ranks[i]+=.008;channels[i].add('graph')
        ordered=sorted(ranks,key=lambda i:(-ranks[i],self.chunks[i]['path'],self.chunks[i]['start_line']))
        # Limit repeated windows so one large file cannot consume the pack.
        selected=[];per_file=Counter();chars=0
        for i in ordered:
            chunk=dict(self.chunks[i])
            # Complete small functions cut by a retrieval window. A hit on a
            # declaration/docstring must not hide the implementation below it.
            start,end=chunk['start_line'],chunk['end_line']
            for symbol in self.symbols[chunk['path']]:
                bounds=symbol['range']
                if bounds['start_line']<=end and bounds['end_line']>=start:
                    start=min(start,bounds['start_line']);end=max(end,bounds['end_line'])
            content='\n'.join(self.snapshot['sources'][chunk['path']].splitlines()[start-1:end])
            if len(content)<=5000 and end-start<140 and (start,end)!=(chunk['start_line'],chunk['end_line']):
                eid=add_evidence(self.snapshot,chunk['path'],start,end,'symbol_context')
                chunk.update(start_line=start,end_line=end,text=content,
                             evidence_id=eid,index_chunk_id=chunk['id'],id='context_'+eid.removeprefix('ev_'),
                             content_hash=hashlib.sha256((chunk['path']+'\n'+content).encode()).hexdigest())
            if per_file[chunk['path']]>=2 or chars+len(chunk['text'])>max_chars:continue
            per_file[chunk['path']]+=1;chars+=len(chunk['text'])
            selected.append({**chunk,'score':round(ranks[i],5),'channels':sorted(channels[i])})
            if len(selected)>=limit:break
        return dict(snapshot_id=self.snapshot['id'],query=query,expanded_query=expanded_query,intent=intent,mode=self.value['summary']['mode'],
                    chunks=selected,evidence_ids=list(dict.fromkeys(c['evidence_id'] for c in selected)),
                    truncated=len(selected)<len(ranks),characters=chars)


def load_index(snapshot,store,settings):
    value=store.retrieval_index(snapshot['id'])
    embedder=Embedder(settings,store.root/'models')
    if value is None:raise ValueError('当前快照尚未建立检索索引，请重新分析')
    if value['embedding_identity']!=embedder.identity:
        raise ValueError('Embedding 配置已变化，请切回快照所用模型或重新分析')
    return HybridIndex(snapshot,value,embedder,store)

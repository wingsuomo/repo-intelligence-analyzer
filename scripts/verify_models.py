"""Opt-in real-model E2E and labelled retrieval evaluation (uses configured LLM).

Run: .venv/bin/python scripts/verify_models.py
Outputs are local under var/model-verification, never confused with mock tests.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from apps.api.analyzer import analyze
from apps.api.store import Store
from services.intelligence.config import Settings
from services.intelligence.evidence import validate_snapshot
from services.intelligence.workflow import generate_snapshot,answer_question
from services.intelligence.retrieval import load_index


def main():
    settings=Settings.load();settings.validate()
    if settings.llm_provider=='none' or settings.embedding_provider=='none':
        raise SystemExit('Configure both real generation and embedding providers first')
    destination=ROOT/'var/model-verification';destination.mkdir(parents=True,exist_ok=True)
    repo_path=destination/'receipt-flow';repo_path.mkdir(exist_ok=True)
    if not (repo_path/'.git').exists():
        for file in (ROOT/'tests/fixtures/receipt_flow').iterdir():
            if file.is_file():(repo_path/file.name).write_bytes(file.read_bytes())
        for args in [['init','-q'],['add','.'],['-c','user.name=Model Verification','-c','user.email=fixture@example.invalid','commit','-qm','Ground truth fixture']]:
            subprocess.run(['git','-C',str(repo_path),*args],check=True)
    repo=dict(id='verification-receipts',name='Receipt Flow',path=str(repo_path))
    store=Store(destination/'data');store.put('repos',repo)
    # Reuse this application's model cache without duplicating its download.
    cache=store.root/'models'
    if not cache.exists():cache.symlink_to(ROOT/'var/models',target_is_directory=True)
    def stage(name,*progress):print(json.dumps({'stage':name,'progress':progress}),flush=True)
    snapshot=analyze(repo,'HEAD',stage,options={'intelligence_configuration':settings.identity()})
    snapshot=generate_snapshot(snapshot,store,settings,'real-model-'+snapshot['id'],stage,lambda:None)
    validate_snapshot(snapshot);store.publish(snapshot)
    (destination/'snapshot.json').write_text(json.dumps(snapshot,ensure_ascii=False,indent=2))
    index=load_index(snapshot,store,settings)
    evaluation=[]
    for test in json.loads((ROOT/'tests/fixtures/retrieval_truth.json').read_text()):
        hits=index.search(test['question'],limit=5)
        actual={c['path'] for c in hits['chunks']};expected=set(test['paths'])
        evaluation.append({**test,'retrieved_paths':sorted(actual),'recall_at_5':len(actual&expected)/len(expected)})
    answer=answer_question(snapshot,store,settings,'订单支付被拒绝后会保存收据吗？说明跨文件处理流程。')
    (destination/'answer.json').write_text(json.dumps(answer,ensure_ascii=False,indent=2))
    report=dict(real_model=True,model=settings.llm_model,embedding=settings.embedding_model,
                snapshot_id=snapshot['id'],pages=len(snapshot['pages']),business_flows=sum(f['flow_kind']=='business_flow' for f in snapshot['flows']),
                answer_claims=len(answer['claims']),evidence_validation=validate_snapshot(snapshot),
                retrieval=evaluation,mean_recall_at_5=sum(e['recall_at_5'] for e in evaluation)/len(evaluation))
    (destination/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps(report,ensure_ascii=False),flush=True)


if __name__=='__main__':main()

"""Reproduce BF/F, then pack the same question with the frozen light G."""
import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

OUT = Path(__file__).resolve().parent
ART = OUT.parent
ROOT = ART.parent
sys.path.insert(0, str(ROOT))
os.environ['TIKTOKEN_CACHE_DIR'] = str(ROOT/'data/project_demo/tokenizers')
from project_demo import evidence_retrieval as retrieval
from project_demo.answer import AnswerModel
from project_demo.dataset import load_dataset
from project_demo.evidence_packing import pack
from project_demo.local_embedding import LocalEmbedding, QUERY_INSTRUCTION

def read(p):
    return json.loads(p.read_text())

def save(p, v):
    p.write_text(json.dumps(v, ensure_ascii=False, indent=1)+'\n')

def suite():
    return [json.loads(x) for x in next((ROOT.parent/'datasets').glob('*v5*/evaluation/bf_all20/questions.jsonl')).read_text().splitlines()]

async def main():
    import numpy as np
    import zvec
    ds = load_dataset(next((ROOT.parent/'datasets').glob('*v5*')), 'app_focus')
    meta = read(ART/'eval-v5-bf-all20/manifest.json')
    runtime = ROOT/'data/project_demo/v5-natural-runtime'
    index = runtime/'datasets'/ds.id/meta['index']
    assert ds.digest == meta['digest'] and ds.cutoff == meta['cutoff'] and all(r['is_simulated'] for r in ds.records.values())
    model = AnswerModel('',meta['model'],'',32768,8192,1800,'','o200k_base')
    qs=suite()
    queries=[f"Instruct: {QUERY_INSTRUCTION}\nQuery:{q['question']}" for q in qs]
    key=hashlib.sha256(json.dumps(queries,ensure_ascii=False).encode()).hexdigest()
    qfile=runtime/'experiments/fact-title'/meta['index']/'queries'/key/'0.npy'
    vectors=np.load(qfile,allow_pickle=False) if qfile.exists() else LocalEmbedding(runtime/'models')._embed(queries)
    coll=zvec.open(str(index/'zvec_data/entities'), zvec.CollectionOption(read_only=True))
    fg={}
    for f in (ART/'eval-v5-bg-shared-packing-offline').glob('FG*-G.json'):
        group=read(f)
        fg[json.loads(group['messages'][1]['content'])['question']]=(f.name[:4],group)
    for row,vector in zip(qs,vectors,strict=True):
        case,q=row['bf_id'],row['question']
        cache=read(ART/'eval-v5-fg-main10/FG02-retrieval.json' if case=='BF13' else ART/'eval-v5-bf20-f-hybrid'/f'{case}-retrieval.json')
        hits=coll.query(zvec.Query('embedding',vector=list(vector)),topk=10)
        entities=[h.fields['entity_id'] for h in sorted(hits,key=lambda h:(h.score,h.fields['entity_id']))]
        async def search(client,collection,*args):
            return entities if collection=='entities' else cache.get('fact_vector_hits',cache['fact_hits'])
        with patch.object(retrieval,'query_original_vectors',AsyncMock(return_value=cache['vector'])),patch.object(retrieval,'search',search):
            records,snap,audit=await retrieval.retrieve('http://unused',index,ds,q,'项目A',('G',),ds.cutoff)
        assert audit['O']==cache['O'] and audit['path_ranking']=='light'
        f_input=await pack(model,'F',q,'项目A',ds.cutoff,records,snap,shared_columns=True)
        archived_f=read(ART/'eval-v5-fg20-f-packing-offline/FG02.json' if case=='BF13' else ART/'eval-v5-bf20-f-packing-offline'/f'{case}.json')
        assert f_input['messages']==archived_f['messages'],case
        g=await pack(model,'G',q,'项目A',ds.cutoff,records,snap,graph_delivery='bundled',shared_columns=True)
        reuse=None
        if q in fg:
            reuse,arch=fg[q]
            assert g['messages']==arch['messages'] and g['input_sha256']==arch['optimized_sha256'],case
        save(OUT/f'{case}-input.json',dict(case=case,question_id=row['question_id'],digest=ds.digest,index=index.name,
             model=meta['model'],reuse=reuse,input_sha256=g['input_sha256'],input_tokens=g['input_tokens'],messages=g['messages'],
             source_ids=g['source_ids'],O=audit['O'],T=audit['T'],H=audit['H'],f_sha256=f_input['input_sha256']))
        print(case,reuse or 'new',g['input_tokens'],flush=True)
if __name__=='__main__':
    asyncio.run(main())

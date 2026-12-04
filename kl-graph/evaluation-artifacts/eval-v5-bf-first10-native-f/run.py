"""Reproduce a BF ten-question batch with the native fact-only engine and the shared original ranking."""
import asyncio
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path
from time import monotonic
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

OUT = Path(__file__).resolve().parent
ART = OUT.parent
ROOT = ART.parent
second_batch = "--second" in sys.argv[2:]
if second_batch:
    OUT = ART/"eval-v5-bf-last10-native-f"
    OUT.mkdir(exist_ok=True)
sys.path.insert(0, str(ROOT))
os.environ.update(TIKTOKEN_CACHE_DIR=str(ROOT/'data/project_demo/tokenizers'), LITELLM_LOCAL_MODEL_COST_MAP='True')
from project_demo.local_embedding import LocalEmbedding, MODEL_NAME, DIMENSIONS, QUERY_INSTRUCTION
os.environ.update(KL_EMBED_MODEL=MODEL_NAME, KL_EMBEDDING_DIM=str(DIMENSIONS), KL_EMBED_QUERY_INSTRUCTION=QUERY_INSTRUCTION)
from project_demo.dataset import load_dataset
from project_demo.answer import AnswerModel, parse_answer
from project_demo.runtime import write_json

def read(path):
    return json.loads(path.read_text())

meta = read(ART/'eval-v5-bf-all20/manifest.json')
ds = load_dataset(next((ROOT.parent/'datasets').glob('*v5*')), 'app_focus')
assert ds.digest == meta['digest'] and all(r['is_simulated'] for r in ds.records.values())
cases = [json.loads(line) for line in (ds.root/'evaluation/bf_all20/questions.jsonl').read_text().splitlines()]
cases = cases[10:20] if second_batch else cases[:10]
assert [q['bf_id'] for q in cases] == [f'BF{i:02}' for i in (range(11,21) if second_batch else range(1,11))]

def retrieval_cache(case):
    if case == "BF13":
        return read(ART/"eval-v5-fg-main10/FG02-retrieval.json")
    return read(ART/"eval-v5-bf20-f-hybrid"/f"{case}-retrieval.json")

async def prepare():
    import httpx
    import kl_server
    from project_demo import evidence_retrieval as retrieval
    from project_demo.evidence_packing import pack
    from kl_graph.query.engine import QueryEngine
    from kl_graph.storage.sqlite_store import SQLiteStore
    from kl_graph.storage.zvec_vector_store import ZvecVectorStore
    runtime = ROOT/'data/project_demo/v5-natural-runtime'
    index = runtime/'datasets'/ds.id/meta['index']
    local = LocalEmbedding(runtime/'models')
    model = AnswerModel('',meta['model'],'',32768,8192,1800,'','o200k_base')
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        with sqlite3.connect((index/'knowledge.db').resolve().as_uri()+'?mode=ro',uri=True) as src, sqlite3.connect(tmp/'knowledge.db') as dst:
            src.backup(dst)
        shutil.copytree(index/'zvec_data/facts',tmp/'zvec_data/facts')
        vectors = ZvecVectorStore(tmp/'zvec_data', DIMENSIONS, collections=['facts'])
        engine = QueryEngine(store=SQLiteStore(tmp/'knowledge.db'), qdrant=vectors, pagerank={})
        assert engine.fts_enabled and not engine.reranker.enabled
        async def embed(texts):
            return local._embed(texts)
        kl_server.state.engine,kl_server.state.ready = engine,True
        transport = httpx.ASGITransport(app=kl_server.app)
        clients = SimpleNamespace(AsyncClient=lambda **kw: httpx.AsyncClient(transport=transport,**kw))
        with patch.object(engine.embedder,'_aembed',embed),patch.object(retrieval,'httpx',clients):
            for q in cases:
                case,question=q['bf_id'],q['question']
                cache=retrieval_cache(case)
                control=read(ART/'eval-v5-fg20-f-packing-offline/FG02.json' if case=='BF13' else ART/'eval-v5-bf20-f-packing-offline'/f'{case}.json')
                assert json.loads(control['messages'][1]['content'])['question'] == question
                args=('http://graph',index,ds,question,'项目A',['F'],ds.cutoff)
                with patch.object(retrieval,'query_original_vectors',AsyncMock(return_value=cache['vector'])):
                    with patch.object(retrieval,'search',AsyncMock(return_value=cache.get('fact_vector_hits',cache['fact_hits']))):
                        records,base,_=await retrieval.retrieve(*args)
                        current=await pack(model,'F',question,'项目A',ds.cutoff,records,base,shared_columns=True)
                    records,snap,audit=await retrieval.retrieve(*args,fact_retrieval='native')
                assert audit['O']==cache['O']
                group=await pack(model,'F',question,'项目A',ds.cutoff,records,snap,shared_columns=True)
                assert group['input_tokens']<=8192 and not group['paths']
                assert group['messages'][0]==control['messages'][0]
                write_json(OUT/f'{case}-input.json',dict(case=case,digest=ds.digest,index=index.name,model=meta['model'],
                           control_matches_archive=current['messages']==control['messages'],
                           audit=audit,**{k:group[k] for k in ('source_ids','messages','input_sha256','input_tokens','decisions')}))
                print(case,'prepared',group['input_tokens'],'grounded',len(audit['T']),'control',current['messages']==control['messages'],flush=True)

async def control():
    from project_demo import evidence_retrieval as retrieval
    from project_demo.evidence_packing import pack
    index=ROOT/'data/project_demo/v5-natural-runtime/datasets'/ds.id/meta['index']
    model=AnswerModel('',meta['model'],'',32768,8192,1800,'','o200k_base')
    for q in cases:
        case=q['bf_id']
        if read(OUT/f'{case}-input.json')['control_matches_archive']:
            continue
        cache=retrieval_cache(case)
        with patch.object(retrieval,'query_original_vectors',AsyncMock(return_value=cache['vector'])),patch.object(retrieval,'search',AsyncMock(return_value=cache.get('fact_vector_hits',cache['fact_hits']))):
            records,snap,_=await retrieval.retrieve('http://unused',index,ds,q['question'],'项目A',['F'],ds.cutoff)
        group=await pack(model,'F',q['question'],'项目A',ds.cutoff,records,snap,shared_columns=True)
        write_json(OUT/f'{case}-control-input.json',dict(case=case,digest=ds.digest,**{k:group[k] for k in ('messages','input_sha256','input_tokens','source_ids')}))

async def answer(control_only=False):
    from project_demo.codex_bridge import CodexBridge, ChatRequest
    bridge=CodexBridge()
    bridge.verify_login()
    assert bridge.model_name==meta['model']
    async def run(q):
        case=q['bf_id']
        if control_only and read(OUT/f'{case}-input.json')['control_matches_archive']:
            return
        name=case+'-control' if control_only else case
        inp=read(OUT/f'{name}-input.json')
        prompt=inp['messages']
        digest=hashlib.sha256(json.dumps(prompt,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
        assert digest==inp['input_sha256'] and inp['digest']==ds.digest
        assert set(inp['source_ids'])<=ds.records.keys() and json.loads(prompt[1]['content'])['question']==q['question']
        path=OUT/f'{name}-answer.json'
        result=read(path) if path.exists() else dict(input_sha256=digest,attempts=[])
        assert result['input_sha256']==digest
        while not result.get('answer') and len(result['attempts'])<2:
            start=monotonic()
            raw,usage=await bridge._run(ChatRequest(model=bridge.model_name,messages=prompt,temperature=0,max_tokens=1800))
            attempt=dict(raw=raw,usage=usage,seconds=round(monotonic()-start,2))
            result['attempts'].append(attempt)
            try:
                result['answer']=parse_answer(raw,set(inp['source_ids']))
            except ValueError as exc:
                attempt['error']=str(exc)
            write_json(path,result)
        print(case,'answered',bool(result.get('answer')),flush=True)
    outcomes=await asyncio.gather(*(run(q) for q in cases),return_exceptions=True)
    for result in outcomes:
        if isinstance(result,BaseException):
            raise result

if __name__=='__main__':
    asyncio.run({'prepare':prepare,'control':control,'answer':answer,'answer-control':lambda:answer(True)}[sys.argv[1]]())

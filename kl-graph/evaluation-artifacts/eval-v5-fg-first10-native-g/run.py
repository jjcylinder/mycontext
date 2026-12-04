"""FG native G: replay frozen shared dense hits, run real structural retrieval and answer."""
import asyncio
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import sys
import tempfile
from pathlib import Path
from time import monotonic
from types import SimpleNamespace
from unittest.mock import patch

OUT = Path(__file__).resolve().parent
ART = OUT.parent
ROOT = ART.parent
second_batch = "--second" in sys.argv[1:]
if second_batch:
    OUT = ART / 'eval-v5-fg-last10-native-g'
    OUT.mkdir(exist_ok=True)
sys.path.insert(0, str(ROOT))
os.environ['LITELLM_LOCAL_MODEL_COST_MAP'] = 'True'

def read(path):
    return json.loads(path.read_text())

async def main():
    import httpx
    import uvicorn
    from fastapi import FastAPI
    from project_demo.model_setup import setup_chatgpt
    from project_demo.codex_bridge import ChatRequest, CodexBridge
    from project_demo.dataset import load_dataset
    from project_demo.runtime import write_json

    runtime = ROOT / 'data/project_demo/v5-natural-runtime'
    ds = load_dataset(next((ROOT.parent/'datasets').glob('*v5*')), 'app_focus')
    meta = read(ART/'eval-v5-bf-all20/manifest.json')
    assert ds.digest == meta['digest'] and all(r['is_simulated'] for r in ds.records.values())
    index = runtime/'datasets'/ds.id/meta['index']
    bridge = CodexBridge()
    assert bridge.model_name == meta['model']
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    web = FastAPI()
    for router in setup_chatgpt(listener.getsockname()[1], runtime, None):
        web.include_router(router)
    server = uvicorn.Server(uvicorn.Config(web, log_level='warning'))
    serving = asyncio.create_task(server.serve(sockets=[listener]))
    while not server.started:
        if serving.done():
            await serving
            raise RuntimeError("Model bridge failed to start")
        await asyncio.sleep(.05)

    import kl_server
    from kl_graph.storage.sqlite_store import SQLiteStore
    from kl_graph.storage.zvec_vector_store import ZvecVectorStore
    from kl_graph.query.engine import QueryEngine
    from project_demo import evidence_retrieval as retrieval
    from project_demo.evidence_packing import pack
    from project_demo.answer import AnswerModel, parse_answer
    base = ART/('eval-v5-fg-next10' if second_batch else 'eval-v5-fg-main10')
    baseline = ART/'eval-v5-bg-shared-packing-offline'
    qs = {}
    for n in (range(11,21) if second_batch else range(1,11)):
        case = f'FG{n:02}'
        old = read(baseline/f'{case}-G.json')
        q = json.loads(old['messages'][1]['content'])['question']
        qs[q] = (case, read(base/f'{case}-retrieval.json'), old)
    model = AnswerModel('',bridge.model_name,'',32768,8192,1800,'','o200k_base')
    async def originals(base, data_dir, question, records, **kwargs):
        return qs[question][1]['vector']
    async def frozen(client,collection,question,*args):
        cache = qs[question][1]
        return cache['fact_hits' if collection=='facts' else 'entity_hits']

    async def run(q):
        case,cache,old = qs[q]
        infile, answerfile = OUT/f'{case}-input.json',OUT/f'{case}-answer.json'
        if not infile.exists():
            args = ('http://graph',index,ds,q,'项目A',['G'],ds.cutoff)
            records,snap,audit = await retrieval.retrieve(*args,graph_delivery='native')
            assert audit['native_recall']['used_rewrite'], f'{case}: native query rewrite unavailable'
            assert audit['O']==cache['O'] and audit['T']==cache['T']
            group = await pack(model,'G',q,'项目A',ds.cutoff,records,snap,graph_delivery='native',shared_columns=True)
            assert group['messages'][0]==old['messages'][0] and group['input_tokens']<=8192 and not group['paths']
            # Check whether the later F reply-context fix affects the historical bundled control.
            _, legacy, _ = await retrieval.retrieve(*args,graph_delivery='bundled')
            ctrl = await pack(model,'G',q,'项目A',ds.cutoff,records,legacy,graph_delivery='bundled',shared_columns=True)
            if second_batch and ctrl['messages'] != old['messages']:
                write_json(OUT/f'{case}-bundled-input.json',{k:ctrl[k] for k in ('messages','input_sha256','input_tokens','source_ids')})
            write_json(infile, dict(case=case,model=model.model,index=index.name,digest=ds.digest,
                       audit=audit, input_tokens=group['input_tokens'],input_sha256=group['input_sha256'],
                       messages=group['messages'],source_ids=group['source_ids'],
                       current_bundled_matches_archive=ctrl['messages']==old['messages']))
        inp=read(infile)
        digest=hashlib.sha256(json.dumps(inp['messages'],ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
        assert inp['digest']==ds.digest and digest==inp['input_sha256'] and set(inp['source_ids'])<=ds.records.keys()
        print(case,'input',inp['input_tokens'],'H',len(inp['audit']['H']),flush=True)
        result=read(answerfile) if answerfile.exists() else dict(input_sha256=digest,attempts=[])
        assert result['input_sha256']==digest
        while not result.get('answer') and len(result['attempts'])<2:
            start=monotonic()
            raw,usage=await bridge._run(ChatRequest(model=model.model,messages=inp['messages'],temperature=0,max_tokens=1800))
            attempt=dict(raw=raw,usage=usage,seconds=round(monotonic()-start,2))
            result['attempts'].append(attempt)
            try:
                result['answer']=parse_answer(raw,set(inp['source_ids']))
            except ValueError as exc:
                attempt['error']=str(exc)
            write_json(answerfile,result)
        print(case,'answer',bool(result.get('answer')),flush=True)

    try:
        with tempfile.TemporaryDirectory() as scratch:
            tmp=Path(scratch)
            src=sqlite3.connect((index/'knowledge.db').resolve().as_uri()+'?mode=ro',uri=True)
            dest=sqlite3.connect(tmp/'knowledge.db')
            src.backup(dest); dest.close();src.close()
            shutil.copytree(index/'zvec_data',tmp/'zvec_data')
            store=SQLiteStore(tmp/'knowledge.db')
            vectors=ZvecVectorStore(tmp/'zvec_data',1024)
            kl_server.state.engine=QueryEngine(store=store,qdrant=vectors)
            kl_server.state.ready=True
            transport=httpx.ASGITransport(app=kl_server.app)
            client=SimpleNamespace(AsyncClient=lambda **kw:httpx.AsyncClient(transport=transport,**kw))
            queue=iter(qs)
            async def worker():
                for question in queue:
                    await run(question)
            with patch.object(retrieval,'query_original_vectors',originals),patch.object(retrieval,'search',frozen),patch.object(retrieval,'httpx',client):
                await asyncio.gather(worker(),worker())
    finally:
        server.should_exit=True
        await serving
        listener.close()

if __name__=='__main__':
    asyncio.run(main())

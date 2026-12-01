"""Answer frozen BF G requests, reusing exact FG matches and checkpointing valid replies."""
import asyncio
import hashlib
import json
from time import monotonic
from prepare import ART, OUT, ROOT, read, suite
from project_demo.answer import parse_answer
from project_demo.codex_bridge import ChatRequest, CodexBridge
from project_demo.dataset import load_dataset
from project_demo.runtime import write_json

async def main():
    bridge=CodexBridge()
    bridge.verify_login()
    archived=ART/'eval-v5-bg-shared-packing-online'
    meta=read(archived/'manifest.json')
    ds=load_dataset(next((ROOT.parent/'datasets').glob('*v5*')),'app_focus')
    assert meta['model']==bridge.model_name and meta['reasoning']=='low' and meta['requested_max_tokens']==1800
    assert ds.digest==meta['digest'] and all(row['is_simulated'] for row in ds.records.values())
    queue=iter(suite())
    async def worker():
        for item in queue:
            case=item['bf_id']
            data=read(OUT/f'{case}-input.json')
            messages=data['messages']
            digest=hashlib.sha256(json.dumps(messages,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
            payload=json.loads(messages[1]['content'])
            keys={dict(zip(payload['source_excerpt_columns'],row))['id'] for row in payload['source_excerpts']}
            assert digest==data['input_sha256'] and keys==set(data['source_ids']) and keys<=ds.records.keys()
            assert data['input_tokens']<=8192 and payload['question']==item['question'] and ds.digest==data['digest']
            path=OUT/f'{case}-answer.json'
            fg=data['reuse']
            if fg:
                assert meta['input_hashes'][fg]==digest
                result=read(archived/f'{fg}-answer.json'); result['reused_from']=fg
                assert result['input_sha256']==digest and parse_answer(result['attempts'][-1]['raw'],keys)==result['answer']
                write_json(path,result)
            else:
                result=read(path) if path.exists() else dict(input_sha256=digest,attempts=[])
                assert result['input_sha256']==digest
                while not result.get('answer') and len(result['attempts'])<2:
                    t=monotonic()
                    raw,usage=await bridge._run(ChatRequest(model=bridge.model_name,messages=messages,temperature=0,max_tokens=1800))
                    attempt=dict(raw=raw,usage=usage,seconds=round(monotonic()-t,2));result['attempts'].append(attempt)
                    try:result['answer']=parse_answer(raw,keys)
                    except ValueError as e:attempt['error']=str(e)
                    write_json(path,result)
            print(case,fg or len(result['attempts']),bool(result.get('answer')),flush=True)
    await asyncio.gather(worker(),worker())

if __name__=='__main__':
    asyncio.run(main())

"""Generate B and light G answers from the frozen, reviewed shared-column inputs."""
import asyncio
import hashlib
import json
import sys
from pathlib import Path
from time import monotonic

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
OFF = OUT.parent/'eval-v5-bg-shared-packing-offline'
sys.path.insert(0, str(ROOT))
from project_demo.answer import parse_answer
from project_demo.codex_bridge import ChatRequest, CodexBridge
from project_demo.dataset import load_dataset
from project_demo.runtime import write_json


def read(path):
    return json.loads(path.read_text())


async def main():
    ds = load_dataset(next((ROOT.parent/'datasets').glob('*v5*')), 'app_focus')
    bridge = CodexBridge()
    meta = read(OUT.parent/'eval-v5-bf-all20/manifest.json')
    assert all(r['is_simulated'] for r in ds.records.values())
    assert meta['digest']==ds.digest and meta['model']==bridge.model_name
    cases = {}
    hashes = {}
    for file in sorted(OFF.glob('*-?.json')):
        data = read(file)
        messages = data['messages']
        payload = json.loads(messages[1]['content'])
        keys = {dict(zip(payload['source_excerpt_columns'],r))['id'] for r in payload['source_excerpts']}
        digest = hashlib.sha256(json.dumps(messages,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
        assert digest==data['optimized_sha256'] and keys<=ds.records.keys() and data['new_tokens']<=8192
        cases[data['case']] = messages,keys
        hashes[data['case']] = digest
    assert len(cases)==40
    write_json(OUT/'manifest.json', dict(model=bridge.model_name,reasoning='low',requested_max_tokens=1800,budget=8192,
                                         input_hashes=hashes,digest=ds.digest,source=OFF.name))
    if '--check' in sys.argv:
        return
    bridge.verify_login()
    async def run(case):
        path = OUT/f'{case}-answer.json'
        result = read(path) if path.exists() else dict(input_sha256=hashes[case],attempts=[])
        assert result['input_sha256']==hashes[case]
        messages,keys = cases[case]
        for _ in range(len(result['attempts']),2):
            if result.get('answer'):
                break
            start=monotonic()
            raw,usage=await bridge._run(ChatRequest(model=bridge.model_name,messages=messages,temperature=0,max_tokens=1800))
            attempt=dict(raw=raw,usage=usage,seconds=round(monotonic()-start,2))
            result['attempts'].append(attempt)
            try:
                result['answer']=parse_answer(raw,keys)
            except ValueError as exc:
                attempt['error']=str(exc)
            write_json(path,result)
        print(case,'valid' if result.get('answer') else 'invalid',len(result['attempts']),flush=True)
    ordered = ['FG04','FG15',*(k for k in cases if k not in ('FG04','FG15'))]
    # Both workers share the same bridge and cap concurrent provider calls at two.
    pending = iter(ordered)
    async def worker():
        for case in pending:
            await run(case)
    await asyncio.gather(worker(), worker())

if __name__=='__main__':
    asyncio.run(main())

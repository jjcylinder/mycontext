"""Pack FG06 with the frozen original retrieval channel and submit only B."""
import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path
from time import monotonic
from unittest.mock import AsyncMock, patch

OUT = Path(__file__).resolve().parent
ART = OUT.parent
ROOT = ART.parent
sys.path.insert(0, str(ROOT))
os.environ['TIKTOKEN_CACHE_DIR'] = str(ROOT / 'data/project_demo/tokenizers')
from project_demo import evidence_retrieval as retrieval
from project_demo.answer import AnswerModel, parse_answer
from project_demo.codex_bridge import ChatRequest, CodexBridge
from project_demo.dataset import load_dataset
from project_demo.evidence_packing import pack
from project_demo.runtime import write_json

def read(path):
    return json.loads(path.read_text())

async def main(online):
    dataset = load_dataset(next((ROOT.parent / 'datasets').glob('*v5*')), 'app_focus')
    meta = read(ART / 'eval-v5-bf-all20/manifest.json')
    profile = read(ART / 'eval-v5-bg-shared-packing-online/manifest.json')
    assert dataset.digest == meta['digest'] == profile['digest'] and dataset.cutoff == meta['cutoff']
    assert all(r['is_simulated'] for r in dataset.records.values())
    idx = ROOT / 'data/project_demo/v5-natural-runtime/datasets' / dataset.id / meta['index']
    cache = read(ART / 'eval-v5-fg-main10/FG06-retrieval.json')
    g = read(ART / 'eval-v5-bg-shared-packing-offline/FG06-G.json')
    f = read(ART / 'eval-v5-fg20-f-packing-offline/FG06.json')
    question = json.loads(g['messages'][1]['content'])['question']
    assert question == json.loads(f['messages'][1]['content'])['question']
    assert not cache['facet_queries'] and profile['budget'] == 8192 and profile['reasoning'] == 'low'
    with patch.object(retrieval, 'query_original_vectors', AsyncMock(return_value=cache['vector'])):
        records, snapshot, audit = await retrieval.retrieve('http://unused',idx,dataset,question,'项目A',('B',),dataset.cutoff)
    assert audit['O'] == cache['O'] and not snapshot.facts and not snapshot.paths
    model = AnswerModel('',profile['model'],'',32768,8192,1800,'','o200k_base')
    group = await pack(model,'B',question,'项目A',dataset.cutoff,records,snapshot,shared_columns=True)
    assert group['input_tokens'] <= 8192 and not group['paths']
    fingerprint = group['input_sha256']
    dest = OUT / 'FG06-B-answer.json'
    write_json(OUT/'FG06-B-input.json',dict(case='FG06',mode='B',digest=dataset.digest,model=profile['model'],
               cutoff=dataset.cutoff,reasoning='low',O=audit['O'],**group))
    if not online:
        return
    bridge = CodexBridge()
    assert bridge.model_name == profile['model'] and profile['requested_max_tokens'] == 1800
    bridge.verify_login()
    out = read(dest) if dest.exists() else dict(input_sha256=fingerprint,attempts=[])
    assert out['input_sha256'] == fingerprint
    while not out.get('answer') and len(out['attempts']) < 2:
        start=monotonic()
        raw,usage=await bridge._run(ChatRequest(model=bridge.model_name,messages=group['messages'],temperature=0,max_tokens=1800))
        attempt=dict(raw=raw,usage=usage,seconds=round(monotonic()-start,2))
        out['attempts'].append(attempt)
        try:
            out['answer']=parse_answer(raw,set(group['source_ids']))
        except ValueError as e:
            attempt['error']=str(e)
        write_json(dest,out)
    assert out.get('answer')
    print('FG06 B valid',len(out['attempts']),flush=True)

if __name__=='__main__':
    asyncio.run(main('--answer' in sys.argv))

"""Replay frozen BF/B and FG/G retrieval through both packing policies offline."""
import asyncio
import csv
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
os.environ['TIKTOKEN_CACHE_DIR'] = str(ROOT / 'data/project_demo/tokenizers')
from project_demo import evidence_retrieval as retrieval
from project_demo.answer import AnswerModel
from project_demo.dataset import load_dataset
from project_demo.evidence_packing import pack


def read(path):
    return json.loads(path.read_text())


def unpack(group):
    data = json.loads(group['messages'][1]['content'])
    rows = data['source_excerpts']
    if 'source_excerpt_columns' in data:
        rows = [{k:v for k,v in zip(data['source_excerpt_columns'], row) if v is not None} for row in rows]
    return {r['id']:r for r in rows}


async def main(suite, verify_f=False):
    if suite not in ("B", "G"):
        raise ValueError("Choose B for BF or G for FG")
    mode = "F" if verify_f else suite
    folder = next((ROOT.parent/'datasets').glob('*v5*'))
    ds = load_dataset(folder, 'app_focus')
    base = ART/'eval-v5-bf-all20'
    meta = read(base/'manifest.json')
    assert ds.digest == meta['digest'] and ds.cutoff == meta['cutoff']
    index = ROOT/'data/project_demo/v5-natural-runtime/datasets'/ds.id/meta['index']
    model = AnswerModel('', meta['model'], '', 32768, 8192, 1800, '', 'o200k_base')
    bf = [json.loads(line) for line in (folder/'evaluation/bf_all20/questions.jsonl').read_text().splitlines()]
    historic = {r['bf_id']:r['input_sha256'] for r in csv.DictReader((base/'summary.csv').open(encoding='utf-8-sig')) if r['mode']=='B'}
    for i in range(20):
        group = ART/('eval-v5-fg-main10' if i<10 else 'eval-v5-fg-next10')
        fg = f'FG{i+1:02}'
        if suite == 'B':
            case = bf[i]['bf_id']
            q = bf[i]['question']
            if bf[i]['question_id'] == 'FG02':
                cache = read(ART/'eval-v5-fg-main10/FG02-retrieval.json')
                expected = read(ART/'eval-v5-bf-all20-r2/BF13-B-input.json')['input_sha256']
            else:
                cache = read(ART/'eval-v5-bf20-f-hybrid'/f'{case}-retrieval.json')
                expected = historic[case]
        else:
            case = fg
            cache = read(group/f'{case}-retrieval.json')
            archive = read(group/f'{case}-G-input.json')
            q = json.loads(archive['messages'][1]['content'])['question']
            expected = archive['input_sha256']
        assert not cache['facet_queries']
        async def search(client, collection, *args):
            if collection == 'facts' and 'fact_vector_hits' in cache:
                return cache['fact_vector_hits']
            return cache[{'facts':'fact_hits', 'entities':'entity_hits'}[collection]]
        with patch.object(retrieval, 'query_original_vectors', AsyncMock(return_value=cache['vector'])), patch.object(retrieval, 'search', search):
            records, snapshot, audit = await retrieval.retrieve('http://unused', index, ds, q, '项目A', (mode,), ds.cutoff)
        assert audit['O']==cache['O']
        if mode=='G':
            assert audit['T']==cache['T'] and audit['H']==cache['H'] and audit['path_ranking']=='light'
        if verify_f:
            if suite == 'G' or case == 'BF13':
                fcase = fg if suite == 'G' else 'FG02'
                archive_f = ART/'eval-v5-fg20-f-packing-offline'/f'{fcase}.json'
            else:
                archive_f = ART/'eval-v5-bf20-f-packing-offline'/f'{case}.json'
            actual = await pack(model, 'F', q, '项目A', ds.cutoff, records, snapshot, shared_columns=True)
            assert actual['messages'] == read(archive_f)['messages'], case
            print(case, 'F input matches archive', flush=True)
            continue
        # Original pass is identical across variants. Cache only token counts within this case.
        counter = model.count
        memo = {}
        async def cached(messages):
            digest = hashlib.sha256(json.dumps(messages, ensure_ascii=False).encode()).digest()
            if digest not in memo:
                memo[digest] = await counter(messages)
            return memo[digest]
        with patch.object(AnswerModel, 'count', staticmethod(cached)):
            args = (model,mode,q,'项目A',ds.cutoff,records,snapshot)
            old = await pack(*args)
            assert old['input_sha256'] == expected, case
            new = await pack(*args, shared_columns=True)
        before, after = unpack(old), unpack(new)
        assert list(after)[:len(before)] == list(before)
        for key,row in before.items():
            assert all(after[key].get(k)==v for k,v in row.items() if k not in ('source_ranges','content','paths'))
            for start,end in row['source_ranges']:
                assert any(l<=start<=end<=h for l,h in after[key]['source_ranges'])
        for key,row in after.items():
            assert row['content']=='\n[…]\n'.join(records[key]['content'][l:h] for l,h in row['source_ranges'])
        assert all(new['paths'][key]==v for key,v in old['paths'].items())
        for key,path in new['paths'].items():
            assert after[key]['paths']==path
            assert all(h['origin'] in after and h['target'] in after for h in path)
            for span in snapshot.paths[key].spans:
                assert any(l<=span.start<=span.end<=h for l,h in after[span.source]['source_ranges'])
        assert new['input_tokens']==await counter(new['messages'])<=8192
        diff={key:row for key,row in after.items() if row!=before.get(key)}
        artifact=dict(case=case,mode=mode,baseline_sha256=expected,optimized_sha256=new['input_sha256'],
                      old_tokens=old['input_tokens'],new_tokens=new['input_tokens'],old_sources=len(before),new_sources=len(after),
                      old_paths=len(old['paths']),new_paths=len(new['paths']),changed_excerpts=diff,messages=new['messages'])
        (OUT/f'{case}-{mode}.json').write_text(json.dumps(artifact,ensure_ascii=False,indent=1)+'\n')
        print(case,mode,len(before),len(after),len(diff),flush=True)

if __name__=='__main__':
    asyncio.run(main(sys.argv[1], '--verify-f' in sys.argv[2:]))

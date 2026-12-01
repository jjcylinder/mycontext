"""Audit final G excerpts against the frozen BF rubric, then compile the paired scores."""
from collections import defaultdict
import csv
import json
from pathlib import Path

OUT=Path(__file__).resolve().parent
ART=OUT.parent
OFF=ART/'eval-v5-bg-shared-packing-offline'
ON=ART/'eval-v5-bg-shared-packing-online'
def read(p):return json.loads(p.read_text())
def rows(p):
    with p.open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
def write(p,rs):
    with p.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=rs[0],lineterminator='\n');w.writeheader();w.writerows(rs)
def excerpts(d):
    p=json.loads(d['messages'][1]['content']);return {r['id']:r for v in p['source_excerpts'] for r in [dict(zip(p['source_excerpt_columns'],v))]}
def covers(old,g,ids):
    return ids and all(k in old and k in g and all(any(a<=l<=h<=b for a,b in g[k]['source_ranges']) for l,h in old[k]['source_ranges']) for k in ids)
def inputs():
    bases=rows(OFF/'atomic-review.csv')
    frows=rows(ART/'eval-v5-bf20-f-packing-offline/atom-review.csv')
    alt=rows(ART/'eval-v5-fg20-f-packing-offline/atomic-review.csv')
    manual={ (r['case'],r['atom']):r for r in rows(OUT/'input-review.csv')} if (OUT/'input-review.csv').exists() else {}
    data=[];pending=[]
    for key in sorted({r['case'] for r in bases if r['mode']=='B'}):
        g=excerpts(read(OUT/f'{key}-input.json'))
        b=excerpts(read(OFF/f'{key}-B.json'))
        f=excerpts(read(ART/'eval-v5-fg20-f-packing-offline/FG02.json' if key=='BF13' else ART/'eval-v5-bf20-f-packing-offline'/f'{key}.json'))
        for r in [r for r in bases if r['case']==key]:
            atom=r['atom']; sources=r['sources'].split()
            fr=next(v for v in (alt if key=='BF13' else frows) if v['atom']==atom and (v.get('case')=='FG02' if key=='BF13' else v.get('bf_id')==key))
            fs=fr.get('sources',fr.get('source_ids','')).split()
            if int(r['new']) and covers(b,g,sources):score=1;refs=' '.join(sources);note='B 已评分依据的全部原文区间保留'
            elif int(fr.get('new',fr.get('packed',0))) and covers(f,g,fs):score=1;refs=' '.join(fs);note='F 已评分依据的全部原文区间保留'
            elif (key,atom) in manual:
                v=manual[key,atom];score=int(v['support']);refs=v['sources'];note=v['note']
                assert not score or refs and set(refs.split())<=g.keys()
            else:pending.append((key,atom,r['criterion'],' '.join(sources),' '.join(fs)));continue
            data.append(dict(case=key,atom=atom,criterion=r['criterion'],input_support=score,sources=refs,note=note))
    for item in pending:print(*item,sep=' | ')
    if not pending:
        assert len(data)==172
        write(OUT/'input-atoms.csv',data)
    return data
if __name__=='__main__':inputs()

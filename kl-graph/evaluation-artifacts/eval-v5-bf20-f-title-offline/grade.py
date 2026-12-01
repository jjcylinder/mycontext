"""Grade frozen final excerpts, after generating candidates without scoring data."""
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parent
ART = OUT.parent
def read(path):
    return json.loads(path.read_text())

def rows(path):
    with path.open(encoding='utf-8-sig') as stream:
        return list(csv.DictReader(stream))

def write(path, records):
    with path.open('w',newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=records[0], lineterminator='\n')
        writer.writeheader()
        writer.writerows(records)

def excerpts(doc):
    p = json.loads(doc['messages'][1]['content'])
    return {v['id']:v for cells in p['source_excerpts']
            for v in [dict(zip(p['source_excerpt_columns'],cells))]}

def covers(before,after,refs):
    return bool(refs) and all(key in before and key in after and
        all(any(a<=l<=h<=b for a,b in after[key]['source_ranges'])
            for l,h in before[key]['source_ranges']) for key in refs)

def main():
    bf=ART/'eval-v5-bf20-f-packing-offline'
    fg=ART/'eval-v5-fg20-f-packing-offline'
    rub=defaultdict(list)
    for r in rows(bf/'atom-review.csv'):
        if r['bf_id']!='BF13':
            rub[r['bf_id']].append((r['atom'],r['criterion'],int(r['packed']),r['source_ids']))
    for r in rows(fg/'atomic-review.csv'):
        if r['case']=='FG02':
            rub['BF13'].append((r['atom'],r['criterion'],int(r['new']),r['sources']))
    summary=[];details=[];pending=[]
    decisions={(r['case'],r['atom']):r for r in rows(OUT/'review.csv')} if (OUT/'review.csv').exists() else {}
    used=set()
    for k in sorted(rub):
        old=read(fg/'FG02.json' if k=='BF13' else bf/f'{k}.json')
        new=read(OUT/f'{k}.json')
        before,after=excerpts(old),excerpts(new)
        points=defaultdict(list)
        for atom,criterion,baseline,refs in rub[k]:
            if baseline and covers(before,after,refs.split()):
                score,witness,reason=1,refs,'原评分所引的全部原文区间均保留'
            elif (k,atom) in decisions:
                item=decisions[k,atom]; score=int(item['score']);witness=item['sources'];reason=item['reason']
                assert score in (0,1) and (not score or witness and set(witness.split())<=after.keys())
                used.add((k,atom))
            else:
                pending.append((k,atom,criterion,baseline,refs));continue
            points[atom.split('.')[0]].append((baseline,score))
            details.append(dict(case=k,atom=atom,criterion=criterion,old=baseline,new=score,sources=witness,reason=reason))
        counts=[sum(pair[j] for group in points.values() for pair in group) for j in (0,1)]
        full=[sum(all(pair[j] for pair in group) for group in points.values()) for j in (0,1)]
        summary.append(dict(case=k,atoms=len(rub[k]),old_atoms=counts[0],new_atoms=counts[1],points=len(points),old_points=full[0],new_points=full[1],
                            old_full=int(counts[0]==len(rub[k])),new_full=int(counts[1]==len(rub[k])),old_sources=len(before),new_sources=len(after),
                            old_tokens=old['final_tokens'],new_tokens=new['input_tokens']))
    if pending:
        for item in pending:print(*item,sep=' | ')
        return 1
    assert len(details)==172 and len(summary)==20 and used==set(decisions)
    assert sum(r['old_atoms'] for r in summary)==167 and sum(r['old_points'] for r in summary)==57
    write(OUT/'atomic-review.csv',details)
    write(OUT/'summary.csv',summary)
    print({k:sum(r[k] for r in summary) for k in summary[0] if k!='case'})
    return 0
if __name__=='__main__':
    sys.exit(main())

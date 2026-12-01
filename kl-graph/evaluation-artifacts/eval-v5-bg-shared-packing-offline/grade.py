"""Compare final inputs with the frozen BF and FG rubrics after retrieval."""
import csv
import json
from collections import defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parent
ART = OUT.parent


def rows(path):
    with path.open(encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def save(path, data):
    with path.open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=data[0], lineterminator='\n')
        writer.writeheader()
        writer.writerows(data)


def rubrics():
    for r in rows(ART/'eval-v5-bf-all20/atom-review.csv'):
        if r['mode']=='B' and r['bf_id']!='BF13':
            yield r['bf_id'],r['atom'],r['criterion'],int(r['input_support']),r['source_ids']
    for r in rows(ART/'eval-v5-bf-all20-r2/BF13-B-review.csv'):
        yield 'BF13',r['atom'],r['criterion'],int(r['input_support']),r['source_ids']
    for batch in ('main10','next10'):
        for r in rows(ART/f'eval-v5-fg-{batch}/atomic-review.csv'):
            if r['方案']=='G':
                yield r['题号'],r['原子项'],r['评分口径'],int(r['输入覆盖']),r['输入依据']


# Human-readable review of new excerpts in cases with prior omissions.
# Decoding, scoring, and case labels are independent of the packer.
notes = {
    'BF18':'新增材料交代晨报别名、任务及周报范围，未证实晨报消息后来恢复可检索。',
    'BF19':'新增材料涉及周报查询、翻译的排版检查及应用分工，未给出摘要或公函目标语言路径的回归状态。',
    'FG01':'XWR3-04 说明周报采购单待回签消息可查，不能据此确定晨报来源恢复。',
    'FG18':'新增周报、润色和公函记录，没有交代法语文档翻阿语。',
}
gains = {('FG04','2.1'), ('FG15','3.1')}
results = []
ledger = []
groups = defaultdict(list)
for case,atom,criterion,old,src in rubrics():
    groups[case].append((atom,criterion,old,src))
for case, atoms in sorted(groups.items()):
    mode = 'B' if case.startswith('BF') else 'G'
    data = json.loads((OUT/f'{case}-{mode}.json').read_text())
    payload = json.loads(data['messages'][1]['content'])
    evidence = {r['id']:r['content'] for row in payload['source_excerpts']
                for r in [dict(zip(payload['source_excerpt_columns'],row))]}
    points = defaultdict(list)
    for atom,criterion,old,src in atoms:
        new = old
        note = ''
        if (case,atom) in gains:
            assert not old and 'D06-S03' in data['changed_excerpts']
            assert 'M-B19，项目B服务别名service-b-release，评测任务EVAL-72' in evidence['D06-S03']
            assert '调用记录返回M-B19' in evidence['T12-02'] and 'APP-B-REPLAY' in evidence['T12-02']
            new,src,note = 1,'D06-S03 T12-02','交叉对照回放返回的构建和构建登记的发布服务，沿用 FG15 原 F 认可的同组依据。'
        elif not old:
            note = notes[case] if data['changed_excerpts'] else '原文节选完整保留，本题未补入其他材料。'
        points[atom.split('.')[0]].append((old,new))
        ledger.append(dict(case=case,mode=mode,atom=atom,criterion=criterion,old=old,new=new,sources=src,note=note))
    counts = [sum(v[j] for p in points.values() for v in p) for j in (0,1)]
    full = [sum(all(v[j] for v in p) for p in points.values()) for j in (0,1)]
    results.append(dict(case=case,mode=mode,atoms=len(atoms),old_atoms=counts[0],new_atoms=counts[1],
                        points=len(points),old_points=full[0],new_points=full[1],old_full=int(full[0]==len(points)),
                        new_full=int(full[1]==len(points)),**{k:data[k] for k in
                        ('old_sources','new_sources','old_paths','new_paths','old_tokens','new_tokens')}))
assert len(results)==40 and len(ledger)==313
save(OUT/'summary.csv',results)
save(OUT/'atomic-review.csv',ledger)

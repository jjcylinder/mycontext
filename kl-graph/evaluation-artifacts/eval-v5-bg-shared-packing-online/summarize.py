"""Compile reviewed answer locations against the frozen atom definitions."""
import csv
import json
from pathlib import Path

OUT = Path(__file__).resolve().parent
ART = OUT.parent
OFF = ART/'eval-v5-bg-shared-packing-offline'

def rows(path):
    with path.open(encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))

def save(name,data):
    with (OUT/name).open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=data[0],lineterminator='\n')
        w.writeheader()
        w.writerows(data)

base = {r['bf_id']:(r['answer_atoms'],r['answer_points'],r['answer_full']) for r in rows(ART/'eval-v5-bf-all20-r2/summary.csv') if r['mode']=='B'}
for batch in ('main10','next10'):
    for r in rows(ART/f'eval-v5-fg-{batch}/summary.csv'):
        if r['方案']=='G':
            base[r['题号']]=(r['答卷原子项'],r['答卷完整要点'],r['整题答全'])
rub = rows(OFF/'atomic-review.csv')
reviews = {}
for line in (OUT/'review.txt').read_text().splitlines():
    if line and not line.startswith('#'):
        case,*locs=line.split()
        assert case not in reviews
        reviews[case]=locs
assert reviews.keys()==base.keys()
keys=dict(p='progress',o='open_issues',c='changes',t='coordination',u='uncertainties')
details=[]; summary=[]
for r in rows(OFF/'summary.csv'):
    case=r['case']
    delivery=json.loads((OUT/f'{case}-answer.json').read_text())
    answers=delivery.get('answer',{})
    scores={}
    for a,loc in zip([a for a in rub if a['case']==case],reviews[case],strict=True):
        refs=[]
        if loc!='-':
            for part in loc.split('+'):
                field=keys[part[0]]
                index=int(part[1:])
                assert answers[field][index]
                refs.append(f'/answer/{field}/{index}')
        hit=int(bool(refs))
        scores.setdefault(a['atom'].split('.')[0],[]).append(hit)
        details.append(dict(case=case,atom=a['atom'],criterion=a['criterion'],input_support=a['new'],answer_coverage=hit,pointers=' '.join(refs)))
    answer_points=sum(all(vals) for vals in scores.values())
    old_atoms,old_points,old_full=map(int,base[case])
    summary.append(dict(case=case,mode=r['mode'],atoms=int(r['atoms']),points=int(r['points']),
                        input_atoms=int(r['new_atoms']),input_points=int(r['new_points']),input_full=int(r['new_full']),
                        answer_atoms=sum(sum(vals) for vals in scores.values()),answer_points=answer_points,
                        answer_full=int(answer_points==len(scores)),old_answer_atoms=old_atoms,old_answer_points=old_points,
                        old_answer_full=old_full,attempts=len(delivery['attempts']),valid=int(bool(answers))))
save('atomic-review.csv',details)
save('summary.csv',summary)
report=['# B、轻量 G 同步装入优化后的线上验证','',
        'BF 使用修订后的二十题（BF13 为 FG02），FG 使用原轻量 bundled 图谱榜。B、F、G 共用共享列名与按原排名补装的规则，最终输入预算为 8,192 token。B、G 直接提交离线归档的 40 份请求。F 使用已经逐题核验输入完全相同的优化版答卷。沿用每题冻结的原子项，完整要点要求其全部原子项得分，整题答全要求所有完整要点得分。','',
        '作答使用已登录的 ChatGPT Codex 默认模型别名和 low 思考设置，每次请求的输出预算为 1,800 token。格式或引用校验失败才以相同输入重试一次，按可交付答卷计分。评分由本轮助手按原标准核对并保存答卷位置，尚未经独立业务人员盲评。','']
def measures(data):
    return [sum(int(v[k]) for v in data) for k in ('atoms','points','input_atoms','input_points','input_full','answer_atoms','answer_points','answer_full')]

report += ['## 共用装入规则的同题对照','',
           '| 题库 | 方案 | 输入原子项 | 答卷原子项 | 输入完整要点 | 答卷完整要点 | 输入可答全题数 | 答卷答全题数 |',
           '|---|---|---:|---:|---:|---:|---:|---:|']
for suite, mode in [('BF','B'),('FG','G')]:
    tested = [v for v in summary if v['mode']==mode]
    if suite=='BF':
        control = [v for v in rows(ART/'eval-v5-bf-all20-r2/summary.csv') if v['mode']=='优化版 F']
    else:
        control = rows(ART/'eval-v5-fg20-f-packing-online/summary.csv')
    for label,group in [(mode,tested),('F',control)]:
        atoms,points,ia,ip,iw,aa,ap,aw = measures(group)
        report.append(f'| {suite} | {label} | {ia}/{atoms} | {aa}/{atoms} | {ip}/{points} | {ap}/{points} | {iw}/20 | {aw}/20 |')
report+=['','F 复用同输入答卷。两套题库分别汇总，其中有重合问句。表中每题每个版本只有一份计分答卷。','']
report += ['## 哪些变化能追溯到证据','',
           '- **B。** 输入覆盖持平，三份答卷出现原子项得分变化。BF01 补写正式 11 包与 LANG-01 的对应关系。BF18 补写周报待回签消息原本可检索。两项均有旧输入依据。BF13 仍写出要补期望答案和判定说明，但漏了补齐后才能完成可训练性检查。',
           '- **G。** FG04 和 FG15 均装入构建登记 D06-S03，对照回放记录 T12-02，答卷写出了 service-b-release 和 M-B19。FG04 同时写明项目 B 的 EVAL-72 已通过，这项旧输入已能支持。FG17 这次写出进入模型输入的限定在输出中丢失，旧输入也已有依据。FG01 多写了一项，整题仍有遗漏。',
           '- **同一流程下的 F 与 G。** 仅 FG06 的最终得分不同。G 凭润色调用日志确认了 doc-polisher 入口，答卷为 10/10，F 为 9/10。FG04、FG15 的补装使 G 在这两题追平 F。两份答卷均未写全的题为 FG01、FG07、FG18。','']
for mode,title in [('B','BF 二十题的 B'),('G','FG 二十题的轻量 G')]:
    subset=[v for v in summary if v['mode']==mode]
    totals={k:sum(v[k] for v in subset) for k in subset[0] if k not in ('mode','case')}
    print(mode,totals)
    report+=['## '+title,'',
             '| 题号 | 优化后输入原子项 | 原答卷 → 新答卷原子项 | 优化后输入完整要点 | 原答卷 → 新答卷完整要点 |',
             '|---|---:|---:|---:|---:|']
    for v in [*subset,dict(case='合计',**totals)]:
        label=v['case']
        if label!='合计':label=f'[{label}]({label}-answer.json)'
        report.append('| '+label+' | {input_atoms}/{atoms} | {old_answer_atoms}/{atoms} → {answer_atoms}/{atoms} | {input_points}/{points} | {old_answer_points}/{points} → {answer_points}/{points} |'.format(**v))
    report+=['','答卷整题答全由 {old_answer_full}/20 变为 {answer_full}/20；新版输入足以支撑 {input_full}/20 题。交付 {valid}/20 份有效答卷，共 {attempts} 次调用。'.format(**totals),'']
report+=['[逐原子项评分与答卷位置](atomic-review.csv) · [逐题统计](summary.csv) · [运行配置与输入指纹](manifest.json) · [输入离线核查](../eval-v5-bg-shared-packing-offline/report.md)']
(OUT/'report.md').write_text('\n'.join(report)+'\n')

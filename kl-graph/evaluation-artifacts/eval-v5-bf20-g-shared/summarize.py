from collections import defaultdict
from grade import ART, OUT, ON, inputs, read, rows, write
import json

ledger=inputs()
old={r['case']:r for r in rows(ON/'summary.csv') if r['mode']=='B'}
fbase={r['bf_id']:r for r in rows(ART/'eval-v5-bf-all20-r2/summary.csv') if r['mode']=='优化版 F'}
locs={k:v for k,*v in (line.split() for line in (OUT/'answer-locations.txt').read_text().splitlines() if line.strip())}
fields=dict(p='progress',c='changes',o='open_issues',t='coordination',u='uncertainties')
results=[];details=[];reused={}; hashes={}; calls=0
for k in sorted(old):
    dat=read(OUT/(k+'-input.json'));ans=read(OUT/(k+'-answer.json')); hashes[k]=dat['input_sha256']
    assert hashes[k]==ans['input_sha256'] and ans['answer'] and dat['input_tokens']<=8192
    if dat['reuse']:reused[k]=dat['reuse']
    else:calls+=len(ans['attempts'])
    scores=defaultdict(list)
    for r,loc in zip([r for r in ledger if r['case']==k],locs[k],strict=True):
        refs=[]
        if loc!='-':
            for token in loc.split('+'):
                field,index=fields[token[0]],int(token[1:])
                assert ans['answer'][field][index]
                refs.append(f'/answer/{field}/{index}')
        hit=int(bool(refs)); supported=int(r['input_support'])
        assert hit<=supported,(k,r['atom'])
        scores[r['atom'].split('.')[0]].append((supported,hit))
        details.append(dict(**r,answer_coverage=hit,pointers=' '.join(refs)))
    counts=[sum(s[i] for group in scores.values() for s in group) for i in (0,1)]
    points=[sum(all(s[i] for s in group) for group in scores.values()) for i in (0,1)]
    results.append(dict(case=k,mode='G',atoms=sum(map(len,scores.values())),points=len(scores),input_atoms=counts[0],answer_atoms=counts[1],input_points=points[0],answer_points=points[1],input_full=int(points[0]==len(scores)),answer_full=int(points[1]==len(scores)),input_tokens=dat['input_tokens'],reused_from=dat['reuse'] or '',new_calls=0 if dat['reuse'] else len(ans['attempts'])))
assert len(details)==172 and len(results)==20
write(OUT/'atomic-review.csv',details)
write(OUT/'summary.csv',results)
gbase={r['case']:r for r in results}
modes=dict(B=old,F=fbase,G=gbase)
cols=['input_atoms','answer_atoms','input_points','answer_points','input_full','answer_full']
totals={m:[sum(int(r[k]) for r in measures.values()) for k in cols] for m,measures in modes.items()}
def table():
    return ['| 方案 | 输入原子项 | 答卷原子项 | 输入完整要点 | 答卷完整要点 | 输入可答全 | 答卷答全 |','|---|---:|---:|---:|---:|---:|---:|',*['| '+m+' | '+' | '.join(f'{n}/{d}' for n,d in zip(nums,[172,172,60,60,20,20]))+' |' for m,nums in totals.items()]]
def pct(r):
    return ' | '.join(f"{r['input_'+metric]}/{r[metric]} → {r['answer_'+metric]}/{r[metric]}" for metric in ['atoms','points'])
lines=['# BF 修订版二十题补测轻量 G','','三组共用 8,192 token 完整输入上限、共享字段名和按原排名补装的规则。F 与 G 使用同一份仅按事实正文编码的索引。G 使用轻量路径排序与 bundled 交付。BF13 已换为 FG02。B、F 复用统一装入的已评分答卷。G 的 20 份请求均重新装入，同时逐题验证共用的 F 检索能复现其已评分请求。','',f'G 生成 17 份新答卷，共 {calls} 次线上调用。BF11、BF13、BF18 与 FG07、FG02、FG01 的完整请求、输入指纹和模型配置相同，复用 3 份已有答卷。沿用 ChatGPT Codex 默认别名、low 思考和 1,800 token 请求输出预算。每题每组计一份有效答卷。按相同的 BF 冻结要点逐项核对，未进行独立业务盲评。','',*table(),'','## 哪些题改变了整题结果','']
def winners(a,b):
    return [k for k in old if int(modes[a][k]['answer_full'])>int(modes[b][k]['answer_full'])]
for a,b in [('G','B'),('F','B'),('G','F')]:
    lines.append(f"- {a} 相对 {b}，新增答全 {', '.join(winners(a,b)) or '无'}，失去答全 {', '.join(winners(b,a)) or '无'}。")
if (OUT/'interpretation.md').exists():lines+=['',(OUT/'interpretation.md').read_text().strip()]
lines+=['','## 逐题对照','','每格按最终输入支撑数 → 答卷覆盖数排列。分母为该题的必要原子项或完整业务要点总数。所有原子项满足才算一个完整业务要点，所有完整要点满足才算整题答全。','','| 题号 | B 原子项 | B 完整要点 | F 原子项 | F 完整要点 | G 原子项 | G 完整要点 |','|---|---:|---:|---:|---:|---:|---:|']
for k in sorted(old):
    lines.append(f'| [{k}]({k}-answer.json) | '+' | '.join(pct(m[k]) for m in modes.values())+' |')
lines+=['','[G 每项输入依据和答卷位置](atomic-review.csv) · [G 逐题统计](summary.csv) · [B 同版本评分](../eval-v5-bg-shared-packing-online/summary.csv) · [F 同版本评分](../eval-v5-bf-all20-r2/summary.csv) · [输入指纹与复用记录](manifest.json)']
(OUT/'report.md').write_text('\n'.join(lines)+'\n')
meta=read(ON/'manifest.json')
(OUT/'manifest.json').write_text(json.dumps(dict(dataset_digest=meta['digest'],model=meta['model'],reasoning=meta['reasoning'],requested_max_tokens=1800,budget=8192,path_ranking='light',graph_delivery='bundled',policy='rank',fact_representation='text',new_calls=calls,reused=reused,input_hashes=hashes),ensure_ascii=False,indent=2)+'\n')
print(totals)

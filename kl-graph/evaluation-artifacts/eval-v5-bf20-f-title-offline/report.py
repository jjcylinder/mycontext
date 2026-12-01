"""Format the per-atom, final-input review; no access to the answer model."""
from grade import OUT, rows

data=rows(OUT/'summary.csv')
assert len(data)==20
total={k:sum(int(r[k]) for r in data) for k in data[0] if k!='case'}
summary='原子项 {old_atoms}/172 → {new_atoms}/172，完整业务要点 {old_points}/60 → {new_points}/60，整题有充分依据 {old_full}/20 → {new_full}/20。'.format(**total)
lines=['# F 的事实向量加入来源标题：修订版 BF 二十题离线验证','',summary,'',
       '两组均为当前共享列名、按原排名补装的 F。对照组向量来自原事实正文；实验组将该条记录已有的标题、换行和原事实正文一起编码，空标题回退到事实正文。标题仅用于检索。命中后按原事实及出处定位引句，既不扩展同文档的其他记录，也不把检索文本当作原文证据。','',
       '两组使用同一批 926 条事实、同一组问句向量、Qwen3-Embedding-0.6B（1024 维）、相同的 Zvec HNSW 余弦索引配置、200 条事实命中上限、前 50 个事实来源、k=20 的 RRF 和 8,192 token 的输入上限。原文检索采用各题冻结的原文向量命中和重算的关键词排名。对照索引用原事实向量独立重建，20/20 最终请求逐字复现已评分的优化版 F 归档。评分时，原有依据全部保留的项沿用原评分；区间有变化或此前缺失的项，按冻结标准复核新输入中的实际文字及等价依据。本轮只评最终输入，不推算答卷成绩。','',
       '| 题号 | 输入原子项（原 → 加标题） | 完整业务要点（原 → 加标题） | 最终来源条数（原 → 加标题） |',
       '|---|---:|---:|---:|']
for r in data:
    lines.append('| [{case}]({case}.json) | {old_atoms}/{atoms} → {new_atoms}/{atoms} | {old_points}/{points} → {new_points}/{points} | {old_sources} → {new_sources} |'.format(**r))
changed=[r for r in rows(OUT/'atomic-review.csv') if r['old'] != r['new']]
if changed:
    lines+=['','## 哪些原子项有变化','','| 题号 | 原子项 | 冻结标准 | 原 → 加标题 | 实际装入的依据 |',
            '|---|---|---|---|---|']
    for r in changed:
        lines.append('| {case} | {atom} | {criterion} | {old} → {new} | {reason} {sources} |'.format(**r))
lines+=['','## 核查依据','',
        '[逐项判分与原文记录](atomic-review.csv) · [逐题统计](summary.csv) · [实验配置](manifest.json) · [原版 BF 成绩](../eval-v5-bf-all20-r2/report.md)','',
        '从 kl-graph 目录用项目虚拟环境依次运行本目录的 replay.py --control、replay.py、grade.py、report.py，可用本地 V5 索引和 Qwen 权重复核。两份事实索引独立存放。简化流程接口选择 modes=["F"]、fact_representation="title_text" 可显式使用已构建的实验索引；默认仍为 text。']
findings=OUT/'findings.md'
if findings.exists():
    lines[4:4]=[findings.read_text().strip(),'']
(OUT/'report.md').write_text('\n'.join(lines)+'\n')

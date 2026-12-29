# 公开题离线回归

对比 V3.1 与数值扩展版，使用相同的离线选项。没有模型回退，也不读取缓存答案。本轮开发已参考错例，以下数据只用于检查修复与退步。原留出实验和简历成绩不变。

| 来源 | 数值题 | V3.1 通过 | 扩展版通过 | 新增通过 | 丢失通过 |
|---|---:|---:|---:|---:|---:|
| 初始题 | 56 | 56 | 56 | 0 | 0 |
| 第二批 | 20 | 20 | 20 | 0 | 0 |
| 第三批 | 20 | 14 | 20 | 6 | 0 |
| 合计 | 96 | 90 | 96 | 6 | 0 |

按完整规则检查数值、单位、工具和引用。另有 68 道定性题，其中 0 道的状态、文字、单位、数值或引用改变。定性答案仍需人工判断。

## 数值题判定变化

| 题号 | 原输出 | 新输出 | 新判定 |
|---|---|---|---|
| F005 | 884 count | 0.15149957 ratio | passed structured checks |
| F008 | 560 score | 16 score | passed structured checks |
| F013 | insufficient | 0.024 ratio | passed structured checks |
| F017 | insufficient | 0.081499611 number | passed structured checks |
| F018 | 639 count | 25064 count | passed structured checks |
| F019 | insufficient | 2.0262223 pp | passed structured checks |

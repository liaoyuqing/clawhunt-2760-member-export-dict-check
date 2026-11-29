# 运行报告 · 会员数据全量导出与数据字典表头核对

- 生成时间：2026-11-29T04:49:56Z
- Python：3.11.9
- 场景：企业 100 / 联系人 300（含软删除 2）/ 标签 12 / 互动 400

## 1 行数口径（AC1）

| 对象 | 接口统计 | CSV 行数 | xlsx 行数 | CSV 物理行 | xlsx 维度 | 结论 |
| --- | --- | --- | --- | --- | --- | --- |
| company | 100 | 100 | 100 | 101 | 101 | PASS |
| contact | 298 | 298 | 298 | 299 | 299 | PASS |
| tag | 12 | 12 | 12 | 13 | 13 | PASS |
| interaction | 400 | 400 | 400 | 801 | 401 | PASS |

联系人表原始行数 300，接口统计 298，差值 2 即两条软删除记录：
raw table count 300 exceeds the exported 298 by 2 soft-deleted rows; the statistics interface must also filter deleted_at IS NULL。

## 2 表头与字典比对（AC2）

| 文件 | 字典字段数 | 文件字段数 | missing | extra | 顺序 | 结论 |
| --- | --- | --- | --- | --- | --- | --- |
| company.csv | 10 | 10 | 0 | 0 | 一致 | PASS |
| company.xlsx | 10 | 10 | 0 | 0 | 一致 | PASS |
| contact.csv | 10 | 10 | 0 | 0 | 一致 | PASS |
| contact.xlsx | 10 | 10 | 0 | 0 | 一致 | PASS |
| tag.csv | 6 | 6 | 0 | 0 | 一致 | PASS |
| tag.xlsx | 6 | 6 | 0 | 0 | 一致 | PASS |
| interaction.csv | 9 | 9 | 0 | 0 | 一致 | PASS |
| interaction.xlsx | 9 | 9 | 0 | 0 | 一致 | PASS |

## 3 脱敏与软删除（AC3）

| 项 | 期望 | 实测 | 结论 |
| --- | --- | --- | --- |
| 会员经理导出联系人数 | 298 | 298 | PASS |
| 中间 4 位为星号且前后段保真 | 298 | 298 | PASS |
| 脱敏失败项 | 0 | 0 | PASS |
| 管理员导出未脱敏 | 298 | 298 | PASS |
| 软删除标识出现在导出中 | 0 | 0 | PASS |

脱敏样例（会员经理导出）：138****0000, 138****0001, 138****0002

同一联系人管理员导出：13800130000, 13800130001, 13800130002

## 4 审计记录（AC4）

| 导出 | 操作人 | 角色 | 范围 | 文件行数 | 合计 |
| --- | --- | --- | --- | --- | --- |
| exp-e420b19e416e | admin@member-space.test | org_admin | all | company=100, contact=298, tag=12, interaction=400 | 810 |
| exp-d12dba245b1d | manager@member-space.test | member_manager | contact | contact=298 | 298 |

## 5 证据文件

| 文件 | 内容 |
| --- | --- |
| logs/pytest-clean.log | 干净环境 pytest -q 的完整 stdout |
| logs/exit-codes.log | 运行命令与退出码 |
| logs/verdict.log | 汇总结论（用例数、变异存活数） |
| logs/mutation-matrix.json | 10 个注入缺陷的逐条结果 |
| logs/ac-evidence.json | 逐项 AC 的期望值与实测值 |
| docs/checks/ac-states.log | 表格化的 AC 状态日志 |

合计校验项 31，通过 31，失败 0。

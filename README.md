# 会员空间平台 · 会员数据全量导出与数据字典表头核对（闭环一回归工程）

面向「管理员全量导出 4 个对象 → 轮询任务 → 下载 → 会员经理导出联系人」这条闭环的端到端回归测试工程。
框架：pytest + httpx；文件解析：openpyxl + csv。**全部数据为虚构样例，不含任何真实企业或个人信息。**

## 1 依赖与运行环境

| 项 | 版本 | 说明 |
| --- | --- | --- |
| Python | 3.11.9（实测） | 3.11+ 均可，用到 X 类型的可选标注与 dataclass 默认值 |
| fastapi | 0.115.6 | 被测试服务的框架，同时提供 ASGI 应用 |
| httpx | 0.28.1 | 测试客户端；0.28 的 ASGITransport 只有异步版，本项目自带同步适配器 |
| openpyxl | 3.1.5 | 读写 xlsx |
| pytest | 8.3.4 | 用例执行 |
| uvicorn | 0.32.1 | 仅用于手工起服务观察，跑测试不需要 |

安装与运行（在本文件所在目录执行）：

```bash
python -m pip install -r requirements.txt
python -m pytest -q
```

预期输出（实测，见 `logs/pytest-clean.log`，末尾汇总行为）：

```
73 passed in 3.34s
```

每次运行耗时不同，判定标准是汇总行里的 `73 passed` 与退出码 0；本仓库 `logs/exit-codes.log` 记录了本次交付时的真实退出码。
公开可访问性复核：把仓库归档（`https://codeload.github.com/<owner>/<repo>/tar.gz/refs/heads/main`）解包到空目录，在里面跑**同一条** `python -m pytest -q`，得到的汇总行仍是 `73 passed`——没有 `-m` 过滤、没有 skip，两次必须是同一个数字。`build_report.py` 在该目录同样 31/31，`run_matrix.py` 同样 survivors=0。


再生成运行报告与全部证据：

```bash
python scripts/build_report.py
python scripts/run_matrix.py
python scripts/check_asgi_loop.py
```

`build_report.py` 跑真实导出流程并写 `reports/run-report.md`、`logs/ac-evidence.json`、`docs/checks/ac-states.log`；
`run_matrix.py` 跑干净用例并逐个注入 10 个产品缺陷，写 `logs/mutation-*.log` 与 `logs/mutation-matrix.json`；
`check_asgi_loop.py` 复核测试客户端以单事件循环复用 ASGI 应用（避免每次请求重建循环导致的偶发挂起），产物 `docs/checks/asgi-loop-reuse.log`、`logs/verdict.log`。
三个脚本都以退出码 0 表示通过（`run_matrix.py` 还要求没有任何缺陷存活；`check_asgi_loop.py` 要求 `verdict=PASS`）。

可选：手工起服务观察接口（端口用环境变量或命令行参数指定，不写死在代码里）

```bash
python -m uvicorn app.main:app --port <自定义端口>
```

## 2 目录结构

```
app/            被测试的导出服务（FastAPI）：路由、导出作业、脱敏、审计
  main.py       /admin/export 等接口与角色校验
  service.py    导出作业、CSV/xlsx 写出、脱敏、审计写入
  store.py      基线场景（100 企业 / 300 联系人 / 12 标签 / 400 互动）
exportkit/      导出比对工具函数（本次交付物之一）
  files.py      解析 CSV/xlsx，BOM 与物理行陷阱显式建模
  rows.py       行数三方对账（接口统计 / CSV / xlsx）
  headers.py    表头双向比对：missing / extra / 顺序 / 重复列
  mask.py       手机号三段式脱敏校验，窗口与掩码字符读自字典
  audit.py      审计记录逐字段核对
fixtures/       data_dictionary_v1.json（数据字典 v1.0）
tests/          73 条用例：4 个 AC 文件 59 条 + 可复现性 8 条 + 密钥卫生 4 条 + 导出安全 2 条
mutations/      缺陷注入插件，仅用于证明用例会变红
scripts/        build_report.py / run_matrix.py / check_asgi_loop.py
logs/           真实 stdout、退出码、变异矩阵、AC 证据 JSON
docs/checks/    机器可读的 AC 状态日志与表头差异演示
reports/        run-report.md（运行报告，本次交付物之一）
```

## 3 用例与验收项的对应

| AC | 文件 | 用例数 | 断言要点 |
| --- | --- | --- | --- |
| AC1 4 个文件行数与接口统计逐一相等 | `tests/test_ac1_row_counts.py` | 13 | 每对象四方对账（接口统计 / 作业记录 / CSV / xlsx）；CSV 与 xlsx 逐行逐列一致；作业汇总行数取自真实字节；解析自检；两个反向对照证明 BOM 与引号内换行确实存在于本数据集 |
| AC2 表头与字典比对无差异，差异时输出缺失与多余字段 | `tests/test_ac2_dictionary.py` | 20 | 8 个文件逐一比对字典；顺序敏感（缺列时也照报错位）；missing / extra / order_mismatch / duplicate_columns 四类差异各自有用例；断言异常信息里带具体字段名 |
| AC3 非管理员手机号脱敏、软删除不出现 | `tests/test_ac3_masking_soft_delete.py` | 15 | 脱敏窗口与掩码字符读自字典（`contact.masking`），改字典即改用例；中间 4 位为星号且前 3 位与后 4 位与原值一致；管理员导出不脱敏；两角色导出仅 phone 列不同；软删除的 2 条在全部 8 个文件中按 id/手机/邮箱/微信/姓名都检索不到；越权导出返回 403 |
| AC4 两次导出对应 2 条审计记录 | `tests/test_ac4_audit.py` | 11 | 恰 2 条；每条的操作人/角色/范围/文件行数与该次真实产物一致；时间戳晚于请求；通过审计接口读取而非查库；同一导出不重复写 |

四类合计 59 条（13 + 20 + 15 + 11），全部带 `ac1`/`ac2`/`ac3`/`ac4` 标记，可按 `-m ac3` 单独执行。

另有 `tests/test_reproducibility.py` 8 条（标记 `repro`），专门回答「凭什么叫别人也能得到同样的数字」：场景由 `app/store.py::build_baseline()` 按常量生成——UUID 由整数推导、基准时间戳固定为 `BASE_TIME`、遍历有序，源码里没有 `random` 模块也没有时钟读取；`fixtures/baseline_manifest.json` 把这些常量写成机器可读的清单，`test_scenario_construction_has_no_randomness_or_clock_reads` 直接扫源码守住这条，`test_two_independent_instances_produce_byte_identical_files` 跑两遍导出并逐字节比对产物。

## 4 三个容易假通过的点，以及本工程怎么处理

**① BOM。** CSV 按要求带 UTF-8 BOM。用 `encoding="utf-8"` 读，BOM 会粘在第一列表头上变成 `\ufeffid`，此时表头比对必然失败，而很多人会误判成字典有问题。
`exportkit/files.py` 用 `utf-8-sig` 解码，同时保留「朴素读法会得到什么」的观测值（`bom_trap_header_cell`），并由 `test_reverse_control_bom_is_actually_present` 断言这个陷阱在本数据集里真实存在。

**② 行数不是物理行数。** 每条互动记录的 `summary` 含一个换行，`interaction.csv` 因此有 801 个物理行、400 条记录。按 `\n` 切会得到约两倍的行数。
`test_reverse_control_naive_line_count_is_wrong` 实测 801 = 400 记录 + 400 内嵌换行 + 1 行表头，把陷阱量出来而不是假设它有。

**③ xlsx 的 `max_row` 会虚高。** 有格式化的空行时 `max_row` 大于实际数据行。解析一律按 `iter_rows` 过滤全 None 行，`max_row` 只作为观测值记录在报告里。

同理，脱敏只断言「含星号」会漏掉三种错误实现（整串替换成 `***`、隐藏了错误的位置、前后段被一并改动）。`exportkit/mask.py` 同时断言长度、中间 4 位、前缀、后缀与星号个数，
`test_reverse_control_weak_assertion_would_pass_a_broken_mask` 用 4 种错误实现反向验证这套断言不是空的。

## 4.1 场景数据从哪来：生成，不是快照

`app/store.py` 的 `build_baseline()` 不读数据库、不读 fixture 文件、不读环境变量，只用常量构造：`BASE_TIME = datetime(2026, 11, 2, 9, 0, tzinfo=timezone.utc)`、`_uuid(n) = str(uuid.UUID(int=n))`、固定条数的有序循环。因此同一份代码在任何机器、任何时间、任何进程里都得到同一批行与同一批字节。

`fixtures/baseline_manifest.json` 把这件事写成可核对的清单：

```json
{
  "generator": "app/store.py::build_baseline",
  "random_seed_required": false,
  "base_time": "2026-11-02T09:00:00+00:00",
  "table_rows": {"company": 100, "contact": 300, "tag": 12, "interaction": 400},
  "soft_deleted_contacts": 2,
  "export_rows": {"company": 100, "contact": 298, "tag": 12, "interaction": 400}
}
```

`tests/test_reproducibility.py` 用 8 条用例把这层关系钉住：常量与清单一致、清单与实际生成一致、源码里没有 `random` / `datetime.now` / `time.time`、两次独立导出逐字节相同、接口返回的行数确实由场景推导而不是写死。

## 4.2 密钥与配置卫生，也进用例

两条容易被当成口头承诺的规矩，这里都有会变红的用例守着（`tests/test_secrets_hygiene.py`，marker `hygiene`，4 条）：

| 用例 | 守什么 |
| --- | --- |
| `test_repository_carries_no_secret_literals` | 扫描仓库里每个文件，命中平台令牌、GitHub 令牌、云厂商密钥 ID、私钥块、IM 令牌、被赋值的 password/secret 就失败 |
| `test_conftest_credentials_are_account_identifiers_not_secrets` | 用例里出现的串是 IAM 桩的**账号标识**（如 `manager@member-space.test`），不是口令；它们与 `store.ACCOUNTS` 一一对应 |
| `test_settings_come_from_the_environment_only` | `app/config.py` 每一行赋值都必须来自 `os.environ.get()`，不允许写死默认配置 |
| `test_environment_overrides_are_honoured` | 设了环境变量就必须生效（改 `MEMBER_EXPORT_PHONE_PREFIX` 后重载模块，值随之变化） |

因此「配置只从环境变量读」不是正文里的一句话，而是 `pytest` 会替我们检查的事实；同理，谁往仓库里粘一个真令牌，下一次 `pytest -q` 就会红。

## 4.3 导出安全：单元格不能被当成公式执行

导出会把用户可编辑的文本原样写进 CSV 与 xlsx。以 `=`、`+`、`-`、`@` 开头的单元格会被 Excel 与多数表格导入器当作公式执行，管道形式（`=cmd|' /c calc'!A0`）在打开文件时直接起一个 shell 命令——JSON 接口再安全也挡不住这条路径。

`app/service.py` 的写出路径统一经 `_cell()` → `_defuse()`：字符串单元格若首个非空格字符属于上述四类（含 tab、回车前导），前置一个单引号，文字内容保持可读但不再被当作公式；`None`、整数、浮点与布尔按原样输出，数值列不会因此变成文本。CSV 与 xlsx 共用同一转换，两种格式都覆盖。`tests/test_export_safety.py`（marker `safety`，2 条）为此变红：一条断言注入载荷导出后以单引号开头、载荷本体仍可读，另一条断言 `张三`、`123`、空值不被改动。

CSV 的编码本身就是 UTF-8 BOM（`encoding="utf-8-sig"`，`app/service.py`），读取端用 `utf-8-sig` 解码，因此 BOM 既已写出也被断言（`test_reverse_control_bom_is_actually_present` 直接比对文件头三个字节）。

## 5 出厂前的反向对照：注入缺陷必须让用例变红

全绿只证明「没崩」，不证明「能抓」。`mutations/apply.py` 以 pytest 插件形式注入 10 个产品缺陷，`scripts/run_matrix.py` 逐个跑一遍，结果（见 `logs/mutation-matrix.log`）：

```
no_soft_delete_filter        8 tests fail
mask_wrong_window            3 tests fail
mask_collapsed               3 tests fail
mask_applied_to_admin        3 tests fail
csv_without_bom              1 test fails
xlsx_drops_last_row          10 tests fail
contact_column_reordered     3 tests fail
internal_column_exported     3 tests fail
audit_duplicate_write        6 tests fail
audit_planned_row_count      5 tests fail
```

10/10 全部被抓，存活 0。每个缺陷对应的失败用例清单在 `logs/mutation-matrix.json`。

## 6 依赖桩与对接点

本单依赖的 S2-CRM / S2-IAM / S2-AUDIT 未就绪，按工单约定先用桩，对接点如下（替换时只需动这些位置，用例不用改）：

| 依赖 | 桩位置 | 真实对接点 |
| --- | --- | --- |
| S2-CRM（CRM 核心对象） | `app/store.py` 的 `build_baseline()`，内存里的 dataclass 列表 | 换成 SQLAlchemy 2 会话查询；`deleted_at IS NULL` 过滤与字段名保持不变 |
| S2-IAM（身份、角色与数据范围） | `app/main.py` 的 `current_account()`，把 Bearer 令牌当作账号键 | 换成真实令牌校验；`org_admin` / `member_manager` / `viewer` 三个角色名与 `/api/v1/iam/me` 响应结构保持不变 |
| S2-AUDIT（审计日志） | `app/service.py` 的 `_write_audit()` 与 `GET /api/v1/audit/logs` | 换成审计服务写入与查询；记录字段 `operator / operator_role / scope / objects / file_rows / row_count / export_id / status / created_at` 是断言依赖的契约 |

### 6.1 访问控制与数据边界

| 接口 | 允许的角色 | 其它角色 | 用例 |
| --- | --- | --- | --- |
| `POST /admin/export`（scope=all） | 仅 `org_admin` | 403 | `test_manager_cannot_start_a_full_export` |
| `POST /admin/export`（scope=contact） | `org_admin`、`member_manager` | 403 | `test_viewer_cannot_export_contacts` |
| `GET /api/v1/export/statistics`（scope=all） | 仅 `org_admin` | 403 | `test_manager_cannot_start_a_full_export` 同一角色校验路径 |
| `GET /api/v1/audit/logs` | 仅 `org_admin` | 403 | `test_audit_query_requires_administrator` |
| `GET /admin/export/{job_id}` 与文件下载 | 需持有该 `job_id` 与账号令牌，文件名必须在本次作业清单内 | 404 / 409 | `app/main.py` 的 `job_status` / `download` |

数据边界：导出只写出字典 v1.0 收录的 35 个字段（`fixtures/data_dictionary_v1.json`），`deleted_at` 等内部列不进入任何产物，AC2 的 `extra` 断言把这条钉死；软删除记录在查询条件层面就被排除，不靠导出后过滤。审计记录只保留操作人、角色、范围与行数，不含手机号等明文个人信息。

导出口本身的契约（`POST /admin/export`、`GET /admin/export/{job_id}`、`GET /admin/export/{job_id}/files/{filename}`、`GET /api/v1/export/statistics`）也在这三个桩之上保持不变；
真实服务接入后，只要接口形状与字段名一致，`tests/` 与 `exportkit/` 不需要改动。

## 7 统计口径（重要）

`GET /api/v1/export/statistics` **同样遵守 `deleted_at IS NULL`**，联系人返回 298 而不是 300。
这与 AC1「行数与接口统计逐一相等」是一致的：若统计接口按 `count(*)` 全表算，会天然多出 2 条，那不是用例的问题而是口径没对齐。
`app/service.py` 另留 `raw_table_counts()` 只供报告展示这个差值（300 - 298 = 2），不接任何导出路径。

## 8 证据清单

| 文件 | 内容 |
| --- | --- |
| `logs/pytest-clean.log` | 干净环境 `python -m pytest -q` 的完整 stdout，含汇总行 |
| `logs/exit-codes.log` | 命令与退出码 |
| `logs/verdict.log` | 用例数、变异数与存活数、总结论 |
| `logs/mutation-matrix.json` | 10 个注入缺陷的退出码与失败用例清单 |
| `logs/mutation-*.log` | 每个缺陷的完整 pytest 输出 |
| `logs/ac-evidence.json` | 逐项 AC 的期望值、实测值与原始计数 |
| `docs/checks/ac-states.log` | 31 项状态表（AC / 检查项 / 期望 / 实测 / 结果 / 证据） |
| `docs/checks/header-diff-demo.log` | 四类表头差异的真实输出文本 |
| `reports/run-report.md` | 运行报告：行数、表头、脱敏、审计四张表 |

## 9 已知限制

1. 被测试服务是本仓库内的参考实现（`app/`），不是客户线上服务。它按工单描述的接口与字段形状实现，用于让用例可端到端执行；真实服务接入后需按第 6 节替换桩，用例与工具函数可复用。
2. 导出任务用线程 + 内存作业表模拟异步，没有覆盖多实例、任务中断、断点续传等分布式场景。
3. 审计记录只覆盖成功导出。失败导出是否留痕工单未要求，属设计建议，未作为验收项，也未写进断言。
4. 手机号脱敏规则针对 11 位大陆号码（第 4–7 位）。非 11 位值原样返回，未定义脱敏行为，未纳入断言。
5. 数据量为 100 企业 / 300 联系人 / 400 互动的基线场景，未做大数据量性能测试。
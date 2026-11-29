"""Produce the machine-readable AC evidence log and the run report.

Everything here is measured: the script runs the real export flow through the
live app, parses the downloaded artifacts, and writes what it observed. The
numbers in reports/run-report.md therefore cannot drift from the artifacts.
"""

from __future__ import annotations

import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    # Running a script puts its own folder, not the project root, on sys.path.
    # Do this before importing the project packages, or a same-named package
    # installed elsewhere on the machine can shadow ours.
    sys.path.insert(0, str(ROOT))

from app import store  # noqa: E402
from app.main import create_app  # noqa: E402
from app.service import FORMATS  # noqa: E402
from exportkit import (  # noqa: E402
    audit_masking,
    check_export_audit,
    check_masked,
    check_two_exports,
    compare_headers,
    explain_off_by,
    load_dictionary,
    load_mask_spec,
    read_csv_table,
    read_xlsx_table,
    reconcile,
)
LOGS = ROOT / "logs"
DOCS = ROOT / "docs" / "checks"
REPORTS = ROOT / "reports"
DICTIONARY = ROOT / "fixtures" / "data_dictionary_v1.json"
MASK_SPEC = load_mask_spec(DICTIONARY)
OBJECTS = ["company", "contact", "tag", "interaction"]


def wait_job(service, job_id: str) -> dict:
    import time

    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        job = service.jobs[job_id]
        if job.status in ("succeeded", "failed"):
            return {
                "job_id": job.job_id,
                "export_id": job.export_id,
                "status": job.status,
                "scope": job.scope,
                "objects": job.objects,
                "row_counts": job.row_counts,
                "files": job.files,
                "directory": job.directory,
                "finished_at": job.finished_at.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            }
        time.sleep(0.05)
    raise RuntimeError("job did not finish: " + job_id)


def main() -> int:
    LOGS.mkdir(parents=True, exist_ok=True)
    DOCS.mkdir(parents=True, exist_ok=True)
    REPORTS.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    app = create_app()
    service = app.state.service
    dictionary = load_dictionary(DICTIONARY)
    baseline = store.build_baseline()
    raw_counts = service.raw_table_counts()
    api_counts = service.statistics("all")

    admin = store.ACCOUNTS["admin@member-space.test"]
    manager = store.ACCOUNTS["manager@member-space.test"]

    admin_job = wait_job(service, service.create_job(admin, "all").job_id)
    manager_job = wait_job(service, service.create_job(manager, "contact").job_id)

    states: list[dict] = []

    def record(ac: str, item: str, expected: object, actual: object, evidence: str) -> None:
        states.append(
            {
                "ac": ac,
                "check": item,
                "expected": str(expected),
                "actual": str(actual),
                "result": "PASS" if str(expected) == str(actual) else "FAIL",
                "evidence": evidence,
            }
        )

    # ---- AC1 -------------------------------------------------------------
    report_rows = []
    for object_name in OBJECTS:
        csv_table = read_csv_table(Path(admin_job["directory"]) / (object_name + ".csv"))
        xlsx_table = read_xlsx_table(Path(admin_job["directory"]) / (object_name + ".xlsx"))
        counts = reconcile(object_name, api_counts[object_name], csv_table, xlsx_table)
        report_rows.append(counts)
        record("AC1", object_name + ".csv rows", api_counts[object_name], csv_table.row_count, "logs/ac-evidence.json")
        record("AC1", object_name + ".xlsx rows", api_counts[object_name], xlsx_table.row_count, "logs/ac-evidence.json")
        record(
            "AC1",
            object_name + " csv vs xlsx identical",
            "true",
            "true" if csv_table.records == xlsx_table.records else "false",
            "logs/ac-evidence.json",
        )
    record(
        "AC1",
        "contact raw table count minus live count",
        "2",
        raw_counts["contact"] - api_counts["contact"],
        "logs/ac-evidence.json",
    )

    # ---- AC2 -------------------------------------------------------------
    header_report = {}
    for object_name in OBJECTS:
        expected = dictionary[object_name]
        for fmt in FORMATS:
            table = (
                read_csv_table(Path(admin_job["directory"]) / (object_name + "." + fmt))
                if fmt == "csv"
                else read_xlsx_table(Path(admin_job["directory"]) / (object_name + "." + fmt))
            )
            diff = compare_headers(object_name, fmt, expected, table.header)
            header_report[object_name + "." + fmt] = {
                "verdict": diff.verdict(),
                "missing": diff.missing,
                "extra": diff.extra,
                "order_mismatch": diff.order_mismatch,
                "duplicate_columns": diff.duplicate_columns,
                "expected_count": len(expected),
                "actual_count": len(table.header),
            }
            record(
                "AC2",
                object_name + "." + fmt + " header vs dictionary",
                "no diff",
                "no diff" if diff.ok else "diff",
                "logs/ac-evidence.json",
            )

    # ---- AC3 -------------------------------------------------------------
    manager_csv = read_csv_table(Path(manager_job["directory"]) / "contact.csv")
    admin_csv = read_csv_table(Path(admin_job["directory"]) / "contact.csv")
    originals = {c.id: c.phone for c in baseline["contacts"]}
    manager_rows = manager_csv.as_dicts()
    admin_rows = admin_csv.as_dicts()
    masked = audit_masking(
        [(row["phone"], originals[row["id"]]) for row in manager_rows], MASK_SPEC
    )
    record("AC3", "manager exported contacts", 298, len(manager_rows), "logs/ac-evidence.json")
    record("AC3", "manager phones correctly masked", 298, masked.masked_ok, "logs/ac-evidence.json")
    record("AC3", "manager masking failures", 0, len(masked.failures), "logs/ac-evidence.json")
    record(
        "AC3",
        "admin phones unmasked",
        298,
        sum(1 for row in admin_rows if "*" not in row["phone"]),
        "logs/ac-evidence.json",
    )
    deleted = baseline["soft_deleted_contacts"]
    leaks = 0
    for contact in deleted:
        for needle in (contact.id, contact.phone, contact.email, contact.wechat, contact.name):
            for row in admin_rows:
                if needle in row.values():
                    leaks += 1
    record("AC3", "soft-deleted identifiers found in contact export", 0, leaks, "logs/ac-evidence.json")
    record("AC3", "soft-deleted contacts in scenario", 2, len(deleted), "logs/ac-evidence.json")

    # ---- AC4 -------------------------------------------------------------
    records = service.audit_records()
    record("AC4", "audit records for two exports", 2, len(records), "logs/ac-evidence.json")
    for job, scope in ((admin_job, "all"), (manager_job, "contact")):
        expected_rows = {
            name: (
                read_csv_table(Path(job["directory"]) / (name + ".csv")).row_count
            )
            for name in job["objects"]
        }
        check = check_export_audit(
            records,
            operator=job["export_id"] and (
                admin.username if scope == "all" else manager.username
            ),
            scope=scope,
            expected_file_rows=expected_rows,
            export_id=job["export_id"],
            not_before="",
        )
        record(
            "AC4",
            scope + " export audit fields consistent",
            "true",
            "true" if check.ok else "false: " + "; ".join(check.problems),
            "logs/ac-evidence.json",
        )
    pair = check_two_exports(records, admin_job["export_id"], manager_job["export_id"])
    record("AC4", "two exports distinguishable", "true", "true" if pair.ok else "false", "logs/ac-evidence.json")

    # ---- demo the three diff classes with real dictionary data -----------
    demo_lines = [
        "Header diff demonstrations, using fixtures/data_dictionary_v1.json field lists.",
        "These are synthetic broken headers built here, not output of the export service:",
        "the exported files themselves match the dictionary with zero differences.",
        "Each block is the exact text the toolkit produces, so the failure message",
        "shown to whoever fixes the export is verifiable outside the test suite.",
        "",
    ]
    real_contact_fields = dictionary["contact"]
    demonstrations = [
        (
            "missing field",
            [name for name in real_contact_fields if name != "wechat"],
        ),
        (
            "extra undocumented field",
            real_contact_fields + ["deleted_at"],
        ),
        (
            "fields reordered",
            [real_contact_fields[0]]
            + [real_contact_fields[i] for i in range(2, len(real_contact_fields))]
            + [real_contact_fields[1]],
        ),
        (
            "duplicated column",
            real_contact_fields + ["phone"],
        ),
    ]
    for label, broken_header in demonstrations:
        diff = compare_headers("contact", "csv", real_contact_fields, broken_header)
        demo_lines.append("### " + label)
        demo_lines.append(diff.summary())
        demo_lines.append("")
    (DOCS / "header-diff-demo.log").write_text(chr(10).join(demo_lines) + chr(10), encoding="utf-8")

    # ---- write the machine-readable state log ----------------------------
    header = "%-4s %-42s %-18s %-18s %-6s %s" % ("AC", "CHECK", "EXPECTED", "ACTUAL", "RESULT", "EVIDENCE")
    lines = [header, "-" * len(header)]
    for state in states:
        lines.append(
            "%-4s %-42s %-18s %-18s %-6s %s"
            % (
                state["ac"],
                state["check"][:42],
                state["expected"][:18],
                state["actual"][:18],
                state["result"],
                state["evidence"],
            )
        )
    failed = [s for s in states if s["result"] != "PASS"]
    lines.append("")
    lines.append("total_checks=%d passed=%d failed=%d" % (len(states), len(states) - len(failed), len(failed)))
    lines.append("generated_at=" + stamp)
    lines.append("python=" + platform.python_version())
    (DOCS / "ac-states.log").write_text(chr(10).join(lines) + chr(10), encoding="utf-8")

    evidence = {
        "generated_at": stamp,
        "python": platform.python_version(),
        "scenario": {
            "companies": len(baseline["companies"]),
            "contacts_total": len(baseline["contacts"]),
            "contacts_soft_deleted": len(deleted),
            "tags": len(baseline["tags"]),
            "interactions": len(baseline["interactions"]),
        },
        "raw_table_counts": raw_counts,
        "statistics_counts": api_counts,
        "statistics_filter": "deleted_at IS NULL",
        "row_reconciliation": [row.line() for row in report_rows],
        "off_by_explanation": explain_off_by(raw_counts["contact"], api_counts["contact"]),
        "headers": header_report,
        "masking": {
            "exported": masked.total,
            "masked_ok": masked.masked_ok,
            "failures": masked.failures,
        },
        "admin_export_files": admin_job["files"],
        "manager_export_files": manager_job["files"],
        "audit_records": records,
        "states": states,
    }
    (LOGS / "ac-evidence.json").write_text(
        json.dumps(evidence, indent=2, ensure_ascii=False) + chr(10), encoding="utf-8"
    )

    # ---- the run report --------------------------------------------------
    report = [
        "# 运行报告 · 会员数据全量导出与数据字典表头核对",
        "",
        "- 生成时间：" + stamp,
        "- Python：" + platform.python_version(),
        "- 场景：企业 %d / 联系人 %d（含软删除 %d）/ 标签 %d / 互动 %d"
        % (
            len(baseline["companies"]),
            len(baseline["contacts"]),
            len(deleted),
            len(baseline["tags"]),
            len(baseline["interactions"]),
        ),
        "",
        "## 1 行数口径（AC1）",
        "",
        "| 对象 | 接口统计 | CSV 行数 | xlsx 行数 | CSV 物理行 | xlsx 维度 | 结论 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in report_rows:
        report.append(
            "| %s | %d | %d | %d | %d | %d | %s |"
            % (
                row.object_name,
                row.api_count,
                row.csv_rows,
                row.xlsx_rows,
                row.csv_physical_lines,
                row.xlsx_declared_rows,
                "PASS" if row.ok else "FAIL",
            )
        )
    report += [
        "",
        "联系人表原始行数 %d，接口统计 %d，差值 %d 即两条软删除记录："
        % (raw_counts["contact"], api_counts["contact"], raw_counts["contact"] - api_counts["contact"]),
        explain_off_by(raw_counts["contact"], api_counts["contact"]) + "。",
        "",
        "## 2 表头与字典比对（AC2）",
        "",
        "| 文件 | 字典字段数 | 文件字段数 | missing | extra | 顺序 | 结论 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for key, item in header_report.items():
        report.append(
            "| %s | %d | %d | %s | %s | %s | %s |"
            % (
                key,
                item["expected_count"],
                item["actual_count"],
                len(item["missing"]),
                len(item["extra"]),
                "一致" if not item["order_mismatch"] else "不一致",
                item["verdict"],
            )
        )
    report += [
        "",
        "## 3 脱敏与软删除（AC3）",
        "",
        "| 项 | 期望 | 实测 | 结论 |",
        "| --- | --- | --- | --- |",
        "| 会员经理导出联系人数 | 298 | %d | %s |" % (len(manager_rows), "PASS" if len(manager_rows) == 298 else "FAIL"),
        "| 中间 4 位为星号且前后段保真 | 298 | %d | %s |" % (masked.masked_ok, "PASS" if masked.masked_ok == 298 else "FAIL"),
        "| 脱敏失败项 | 0 | %d | %s |" % (len(masked.failures), "PASS" if not masked.failures else "FAIL"),
        "| 管理员导出未脱敏 | 298 | %d | %s |"
        % (
            sum(1 for row in admin_rows if "*" not in row["phone"]),
            "PASS" if all("*" not in row["phone"] for row in admin_rows) else "FAIL",
        ),
        "| 软删除标识出现在导出中 | 0 | %d | %s |" % (leaks, "PASS" if leaks == 0 else "FAIL"),
        "",
        "脱敏样例（会员经理导出）：" + ", ".join(row["phone"] for row in manager_rows[:3]),
        "",
        "同一联系人管理员导出：" + ", ".join(row["phone"] for row in admin_rows[:3]),
        "",
        "## 4 审计记录（AC4）",
        "",
        "| 导出 | 操作人 | 角色 | 范围 | 文件行数 | 合计 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for record_item in records:
        report.append(
            "| %s | %s | %s | %s | %s | %d |"
            % (
                record_item["export_id"],
                record_item["operator"],
                record_item["operator_role"],
                record_item["scope"],
                ", ".join("%s=%d" % (k, v) for k, v in record_item["file_rows"].items()),
                record_item["row_count"],
            )
        )
    report += [
        "",
        "## 5 证据文件",
        "",
        "| 文件 | 内容 |",
        "| --- | --- |",
        "| logs/pytest-clean.log | 干净环境 pytest -q 的完整 stdout |",
        "| logs/exit-codes.log | 运行命令与退出码 |",
        "| logs/verdict.log | 汇总结论（用例数、变异存活数） |",
        "| logs/mutation-matrix.json | 10 个注入缺陷的逐条结果 |",
        "| logs/ac-evidence.json | 逐项 AC 的期望值与实测值 |",
        "| docs/checks/ac-states.log | 表格化的 AC 状态日志 |",
        "",
        "合计校验项 %d，通过 %d，失败 %d。" % (len(states), len(states) - len(failed), len(failed)),
        "",
    ]
    (REPORTS / "run-report.md").write_text(chr(10).join(report), encoding="utf-8")

    service.shutdown()
    print(
        "checks=%d passed=%d failed=%d" % (len(states), len(states) - len(failed), len(failed))
    )
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
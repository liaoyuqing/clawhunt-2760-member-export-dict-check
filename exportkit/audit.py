"""Audit trail assertions (AC4).

Counting two audit rows is nearly free: two empty records also produce two.
Each record is therefore pinned to the export it describes - operator, scope,
and per-file row counts taken from the artifact itself, not from a plan.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class AuditCheck:
    problems: list[str] = field(default_factory=list)
    inspected: int = 0

    @property
    def ok(self) -> bool:
        return not self.problems


def check_export_audit(
    records: list[dict[str, Any]],
    operator: str,
    scope: str,
    expected_file_rows: dict[str, int],
    export_id: str,
    not_before: str,
) -> AuditCheck:
    """Validate the single audit record produced by one export."""
    check = AuditCheck()
    matching = [r for r in records if r.get("export_id") == export_id]
    check.inspected = len(matching)
    if len(matching) != 1:
        check.problems.append(
            "expected exactly 1 audit record for export %s, found %d"
            % (export_id, len(matching))
        )
        return check
    record = matching[0]
    if record.get("action") != "export":
        check.problems.append("action is %r, expected export" % record.get("action"))
    if record.get("operator") != operator:
        check.problems.append(
            "operator is %r, expected %r" % (record.get("operator"), operator)
        )
    if record.get("scope") != scope:
        check.problems.append("scope is %r, expected %r" % (record.get("scope"), scope))
    if list(record.get("objects") or []) != list(expected_file_rows):
        check.problems.append(
            "objects %r != exported %r" % (record.get("objects"), list(expected_file_rows))
        )
    recorded_rows = record.get("file_rows") or {}
    for object_name, count in expected_file_rows.items():
        if recorded_rows.get(object_name) != count:
            check.problems.append(
                "file_rows[%s] is %r, artifact has %d"
                % (object_name, recorded_rows.get(object_name), count)
            )
    if record.get("row_count") != sum(expected_file_rows.values()):
        check.problems.append(
            "row_count is %r, sum of artifacts is %d"
            % (record.get("row_count"), sum(expected_file_rows.values()))
        )
    stamped = str(record.get("created_at") or "")
    if not stamped or stamped < not_before:
        check.problems.append(
            "created_at %r precedes the export request %r" % (stamped, not_before)
        )
    if record.get("status") != "succeeded":
        check.problems.append("status is %r, expected succeeded" % record.get("status"))
    return check


def check_two_exports(
    records: list[dict[str, Any]], export_id_one: str, export_id_two: str
) -> AuditCheck:
    """Two exports must yield exactly two records, one per export, distinguishable."""
    check = AuditCheck()
    by_export = {r.get("export_id"): r for r in records}
    if len(records) != 2:
        check.problems.append("expected 2 audit records, found %d" % len(records))
    for export_id in (export_id_one, export_id_two):
        if export_id not in by_export:
            check.problems.append("no audit record for export %s" % export_id)
    first, second = by_export.get(export_id_one), by_export.get(export_id_two)
    check.inspected = len(records)
    if first and second:
        if first.get("operator") == second.get("operator"):
            check.problems.append(
                "both records carry operator %r, the two exports ran under different accounts"
                % first.get("operator")
            )
        if first.get("scope") == second.get("scope"):
            check.problems.append(
                "both records carry scope %r, the two exports used different scopes"
                % first.get("scope")
            )
        if first.get("created_at") == second.get("created_at"):
            check.problems.append("both records share one timestamp")
    return check

"""Row-count reconciliation between exported artifacts and the interface counts (AC1).

The comparison is deliberately three-cornered: CSV vs xlsx vs the statistics
interface. Comparing only one format against the stats lets a writer bug hide
(for example an xlsx writer dropping the last row), and comparing the two
formats only lets a shared filter bug pass.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .files import Table


@dataclass
class RowCountReport:
    object_name: str
    api_count: int
    csv_rows: int
    xlsx_rows: int
    csv_non_empty: int
    xlsx_non_empty: int
    csv_physical_lines: int
    xlsx_declared_rows: int
    mismatches: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.mismatches

    def line(self) -> str:
        return (
            "%-12s api=%4d csv=%4d xlsx=%4d csv_nonempty=%4d xlsx_nonempty=%4d "
            "csv_physical=%4d xlsx_dimension=%4d %s"
            % (
                self.object_name,
                self.api_count,
                self.csv_rows,
                self.xlsx_rows,
                self.csv_non_empty,
                self.xlsx_non_empty,
                self.csv_physical_lines,
                self.xlsx_declared_rows,
                "PASS" if self.ok else "FAIL",
            )
        )


def reconcile(
    object_name: str, api_count: int, csv_table: Table, xlsx_table: Table
) -> RowCountReport:
    report = RowCountReport(
        object_name=object_name,
        api_count=api_count,
        csv_rows=csv_table.row_count,
        xlsx_rows=xlsx_table.row_count,
        csv_non_empty=csv_table.non_empty_row_count,
        xlsx_non_empty=xlsx_table.non_empty_row_count,
        csv_physical_lines=csv_table.physical_lines,
        xlsx_declared_rows=xlsx_table.declared_dimension[0] if xlsx_table.declared_dimension else 0,
    )
    if csv_table.row_count != api_count:
        report.mismatches.append(
            "csv rows %d != api count %d" % (csv_table.row_count, api_count)
        )
    if xlsx_table.row_count != api_count:
        report.mismatches.append(
            "xlsx rows %d != api count %d" % (xlsx_table.row_count, api_count)
        )
    if csv_table.row_count != xlsx_table.row_count:
        report.mismatches.append(
            "csv rows %d != xlsx rows %d" % (csv_table.row_count, xlsx_table.row_count)
        )
    for problem in csv_table.self_check():
        report.mismatches.append("csv self-check: " + problem)
    for problem in xlsx_table.self_check():
        report.mismatches.append("xlsx self-check: " + problem)
    return report


def expected_live_count(raw_count: int, soft_deleted: int) -> int:
    """Interface count for a table whose statistics honour deleted_at IS NULL."""
    return raw_count - soft_deleted


def explain_off_by(raw_count: int, live_count: int) -> str:
    """The explanation reported when someone compares against a raw table count."""
    delta = raw_count - live_count
    if delta == 0:
        return "no soft-deleted rows in this table"
    return (
        "raw table count %d exceeds the exported %d by %d soft-deleted rows; "
        "the statistics interface must also filter deleted_at IS NULL"
    ) % (raw_count, live_count, delta)

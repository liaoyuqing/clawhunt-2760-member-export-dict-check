"""Fault injection used only to prove the suite can fail.

Loaded as a pytest plugin (``-p mutations.apply``). With no MEMBER_EXPORT_MUTATION
in the environment it does nothing, so the normal run is untouched. With a name
set it patches one product behaviour, and the same suite must then go red.

A suite that cannot be made to fail proves nothing about the product; this is the
reverse control for the whole delivery, not a separate feature.
"""

from __future__ import annotations

import os

NAMES = [
    "no_soft_delete_filter",
    "mask_wrong_window",
    "mask_collapsed",
    "mask_applied_to_admin",
    "csv_without_bom",
    "xlsx_drops_last_row",
    "contact_column_reordered",
    "internal_column_exported",
    "audit_duplicate_write",
    "audit_planned_row_count",
]


def pytest_configure(config):
    name = os.environ.get("MEMBER_EXPORT_MUTATION", "").strip()
    if not name:
        return
    if name not in NAMES:
        raise SystemExit("unknown mutation: " + name)
    apply_mutation(name)
    config.addinivalue_line("markers", "mutation: fault injection run")


def apply_mutation(name: str) -> None:
    from app import service

    if name == "no_soft_delete_filter":
        service.live_rows = lambda object_name, data: list(data[service._table(object_name)])

    elif name == "mask_wrong_window":
        service.mask_phone = lambda phone: (
            phone[:7] + "****" if phone and len(phone) == 11 else phone
        )

    elif name == "mask_collapsed":
        service.mask_phone = lambda phone: "***"

    elif name == "mask_applied_to_admin":
        original = service.ExportService._value

        def always_masked(self, object_name, row, column, masked):
            return original(self, object_name, row, column, True)

        service.ExportService._value = always_masked

    elif name == "csv_without_bom":
        import csv as csv_module

        def plain_csv(path, columns, rows):
            columns = list(columns)
            with open(path, "w", encoding="utf-8", newline="") as handle:
                writer = csv_module.writer(handle)
                writer.writerow(columns)
                for row in rows:
                    writer.writerow([service._cell(row.get(col)) for col in columns])

        service.write_csv = plain_csv

    elif name == "xlsx_drops_last_row":
        from openpyxl import Workbook

        def dropping_xlsx(path, columns, rows):
            columns = list(columns)
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "export"
            sheet.append(columns)
            for row in rows[:-1]:
                sheet.append([service._cell(row.get(col)) for col in columns])
            workbook.save(path)

        service.write_xlsx = dropping_xlsx

    elif name == "contact_column_reordered":
        columns = service.EXPORT_COLUMNS["contact"]
        swapped = list(columns)
        swapped[2], swapped[3] = swapped[3], swapped[2]
        service.EXPORT_COLUMNS["contact"] = swapped

    elif name == "internal_column_exported":
        service.EXPORT_COLUMNS["contact"] = list(service.EXPORT_COLUMNS["contact"]) + [
            "deleted_at"
        ]

    elif name == "audit_duplicate_write":
        original_write = service.ExportService._write_audit

        def twice(self, job, row_counts):
            original_write(self, job, row_counts)
            original_write(self, job, row_counts)

        service.ExportService._write_audit = twice

    elif name == "audit_planned_row_count":
        original_audit = service.ExportService._write_audit

        def planned(self, job, row_counts):
            planned_rows = {name: 300 for name in row_counts}
            original_audit(self, job, planned_rows)

        service.ExportService._write_audit = planned

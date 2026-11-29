"""Export comparison toolkit: parsing, header diff, masking, audit, row counts."""

from .audit import AuditCheck, check_export_audit, check_two_exports
from .files import (
    BOM_BYTES,
    BOM_CHAR,
    Table,
    load_artifact,
    naive_split_count,
    read_csv_table,
    read_table,
    read_xlsx_table,
)
from .headers import HeaderDiff, compare_headers, dictionary_meta, load_dictionary
from .mask import MaskCheck, MaskSpec, audit_masking, check_masked, load_mask_spec, masking_is_absent
from .rows import RowCountReport, expected_live_count, explain_off_by, reconcile

__all__ = [
    "AuditCheck",
    "BOM_BYTES",
    "BOM_CHAR",
    "HeaderDiff",
    "MaskCheck",
    "MaskSpec",
    "RowCountReport",
    "Table",
    "audit_masking",
    "check_export_audit",
    "check_masked",
    "check_two_exports",
    "compare_headers",
    "dictionary_meta",
    "expected_live_count",
    "explain_off_by",
    "load_artifact",
    "load_dictionary",
    "load_mask_spec",
    "masking_is_absent",
    "naive_split_count",
    "read_csv_table",
    "read_table",
    "read_xlsx_table",
    "reconcile",
]

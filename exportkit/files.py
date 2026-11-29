"""Artifact parsing: turn a downloaded CSV / xlsx into a Table with honest counts.

Two parsing traps are handled here on purpose, because both silently corrupt
row counts and header comparisons:

1. A UTF-8 BOM attached to the first header cell. Decoding with utf-8-sig strips
   it, and the trap is recorded as bom_trap_header_cell so a test can prove why
   plain utf-8 decoding must not be used.
2. csv rows are not physical lines. A field holding a line break produces two
   physical lines for one record, so counting by splitting on newlines loses
   records; csv.reader honours quoting and wins.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

BOM_CHAR = chr(0xFEFF)
BOM_BYTES = b"\xef\xbb\xbf"


@dataclass
class Table:
    """One parsed export artifact."""

    path: Path
    fmt: str
    header: list[str]
    records: list[list[str]]
    physical_lines: int
    declared_dimension: tuple[int, int] | None = None
    bom_present: bool = False
    bom_trap_header_cell: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def row_count(self) -> int:
        return len(self.records)

    @property
    def parsed_row_count(self) -> int:
        return len(self.records)

    @property
    def non_empty_row_count(self) -> int:
        return sum(1 for row in self.records if any(cell.strip() for cell in row))

    def self_check(self) -> list[str]:
        """Problems with the parsing itself, never with the data."""
        problems: list[str] = []
        if self.parsed_row_count != self.non_empty_row_count:
            problems.append(
                "parsed %d rows but %d are non-empty"
                % (self.parsed_row_count, self.non_empty_row_count)
            )
        if not self.header:
            problems.append("header row is empty")
        if any(cell == "" for cell in self.header):
            problems.append("header contains an empty column name")
        if self.header and self.header[0].startswith(BOM_CHAR):
            problems.append("BOM leaked into the first header cell")
        return problems

    def column(self, name: str) -> list[str]:
        idx = self.header.index(name)
        return [row[idx] if idx < len(row) else "" for row in self.records]

    def as_dicts(self) -> list[dict[str, str]]:
        return [
            {name: (row[idx] if idx < len(row) else "") for idx, name in enumerate(self.header)}
            for row in self.records
        ]

    def all_cell_text(self) -> str:
        chunks = ["|".join(self.header)]
        for row in self.records:
            chunks.append("|".join(row))
        return "\n".join(chunks)


def _bom_trap_cell(raw: bytes) -> str:
    """First header cell as plain utf-8 decoding would deliver it."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:  # pragma: no cover - defensive
        return ""
    rows = [row for row in csv.reader(io.StringIO(text, newline="")) if row]
    return rows[0][0] if rows else ""


def read_csv_table(path: Path) -> Table:
    raw = path.read_bytes()
    bom_present = raw.startswith(BOM_BYTES)
    text = raw.decode("utf-8-sig")
    physical_lines = raw.count(b"\n")
    rows = list(csv.reader(io.StringIO(text, newline="")))
    rows = [row for row in rows if row and any(cell.strip() for cell in row)]
    header = rows[0] if rows else []
    table = Table(
        path=path,
        fmt="csv",
        header=list(header),
        records=[list(row) for row in rows[1:]],
        physical_lines=physical_lines,
        bom_present=bom_present,
        bom_trap_header_cell=_bom_trap_cell(raw) if bom_present else "",
    )
    if physical_lines != len(rows):
        table.notes.append(
            "physical lines %d != csv records %d (embedded line breaks in quoted fields)"
            % (physical_lines, len(rows))
        )
    return table


def read_xlsx_table(path: Path) -> Table:
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = workbook.worksheets[0]
        declared = (sheet.max_row or 0, sheet.max_column or 0)
        rows: list[list[str]] = []
        for values in sheet.iter_rows(values_only=True):
            cells = ["" if v is None else str(v) for v in values]
            if not any(cell.strip() for cell in cells):
                continue
            rows.append(cells)
    finally:
        workbook.close()
    header = rows[0] if rows else []
    table = Table(
        path=path,
        fmt="xlsx",
        header=list(header),
        records=[list(row) for row in rows[1:]],
        physical_lines=declared[0],
        declared_dimension=declared,
        bom_present=False,
    )
    # max_row is recorded above but never used as the row count: formatted empty
    # rows inflate it. The discrepancy stays visible for the run report.
    if declared[0] and declared[0] != len(rows):
        table.notes.append(
            "declared dimension %d rows != %d non-empty rows" % (declared[0], len(rows))
        )
    return table


def read_table(path: Path, fmt: str | None = None) -> Table:
    suffix = (fmt or path.suffix.lstrip(".")).lower()
    if suffix == "csv":
        return read_csv_table(path)
    if suffix == "xlsx":
        return read_xlsx_table(path)
    raise ValueError("unsupported format: " + suffix)


def naive_split_count(path: Path) -> int:
    """The wrong way to count, kept only so a test can prove it is wrong."""
    text = path.read_bytes().decode("utf-8-sig")
    return len([line for line in text.split(chr(10)) if line.strip()])


def load_artifact(directory: Path, object_name: str, fmt: str) -> Table:
    return read_table(directory / (object_name + "." + fmt), fmt)

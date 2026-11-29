"""Export safety: spreadsheet formula injection must not survive the writer.

A text cell that starts with = + - @ is executed as a formula by Excel and by
most spreadsheet importers. The pipe form ("=cmd|' /c calc'!A0") runs a shell
command on open, so an export that copies user text verbatim is an attack
surface even when the JSON API is perfectly safe. Both writers go through the
same canonicalisation, so both formats are checked here.
"""

from __future__ import annotations

import pytest

from app.service import _cell, _defuse, write_csv, write_xlsx
from exportkit import read_csv_table, read_xlsx_table

pytestmark = pytest.mark.safety

COLUMNS = ["id", "name"]
HOSTILE = "=cmd|' /c calc'!A0"


def test_formula_leading_value_is_neutralised_in_both_formats(tmp_path):
    rows = [{"id": "1", "name": HOSTILE}]
    csv_path = tmp_path / "safe.csv"
    xlsx_path = tmp_path / "safe.xlsx"
    write_csv(str(csv_path), COLUMNS, rows)
    write_xlsx(str(xlsx_path), COLUMNS, rows)

    for table in (read_csv_table(csv_path), read_xlsx_table(xlsx_path)):
        cell = table.column("name")[0]
        assert cell.startswith("'"), (table.fmt, cell)
        assert cell == "'" + HOSTILE, (table.fmt, cell)
        # the payload is still readable, only defused
        assert HOSTILE in cell


def test_plain_text_numbers_and_empties_are_left_untouched(tmp_path):
    rows = [
        {"id": 1, "name": "张三"},
        {"id": 2, "name": 123},
        {"id": 3, "name": None},
    ]
    csv_path = tmp_path / "plain.csv"
    xlsx_path = tmp_path / "plain.xlsx"
    write_csv(str(csv_path), COLUMNS, rows)
    write_xlsx(str(xlsx_path), COLUMNS, rows)

    for table in (read_csv_table(csv_path), read_xlsx_table(xlsx_path)):
        assert table.column("name") == ["张三", "123", ""], table.fmt

    assert _cell(None) == ""
    assert _cell(123) == "123"
    assert _cell("张三") == "张三"
    assert _defuse("   =1+1") == "'   =1+1"
    assert _defuse("@sum(1)") == "'@sum(1)"

"""AC2: every file header matches data dictionary v1.0, with named differences.

The comparison is bidirectional and order-sensitive, and the failure message
is asserted to carry the offending field names - a generic "headers differ"
message is useless to whoever has to fix the export.
"""

from __future__ import annotations

import json

import pytest

from exportkit import compare_headers, dictionary_meta, load_dictionary

pytestmark = pytest.mark.ac2

OBJECTS = ["company", "contact", "tag", "interaction"]


def test_dictionary_fixture_is_versioned_and_complete(dictionary):
    meta = dictionary_meta(__import__("pathlib").Path(__file__).resolve().parents[1] / "fixtures" / "data_dictionary_v1.json")
    assert meta["dictionary_version"] == "1.0"
    assert set(dictionary["objects"]) == set(OBJECTS)
    for name, spec in dictionary["objects"].items():
        assert spec["fields"], name
        assert spec["soft_delete_column"] == "deleted_at", name
        assert spec["key_field"] == "id", name
    assert dictionary["objects"]["contact"]["pii_fields"] == ["phone", "email", "wechat"]


@pytest.mark.parametrize("object_name", OBJECTS)
@pytest.mark.parametrize("fmt", ["csv", "xlsx"])
def test_header_matches_dictionary(full_export, dictionary, object_name, fmt):
    expected = list(dictionary["objects"][object_name]["fields"])
    actual = full_export.table(object_name, fmt).header
    diff = compare_headers(object_name, fmt, expected, actual)
    assert diff.ok, diff.summary()
    assert diff.missing == []
    assert diff.extra == []
    assert diff.order_mismatch == []
    assert diff.duplicate_columns == []


def test_header_order_matches_dictionary_exactly(full_export, dictionary):
    """Field set equality is not enough: downstream readers address by position."""
    for object_name in OBJECTS:
        expected = list(dictionary["objects"][object_name]["fields"])
        assert full_export.csv_table(object_name).header == expected, object_name


def test_headers_are_ascii_snake_case_without_normalisation(dictionary):
    """No case folding happens anywhere; a stray camelCase would be caught here."""
    import re

    pattern = re.compile(r"^[a-z][a-z0-9_]*$")
    for object_name, spec in dictionary["objects"].items():
        for field in spec["fields"]:
            assert pattern.match(field), (object_name, field)


def test_csv_and_xlsx_headers_are_identical(full_export):
    for object_name in OBJECTS:
        assert (
            full_export.csv_table(object_name).header
            == full_export.xlsx_table(object_name).header
        ), object_name


def test_diff_reports_missing_field_by_name():
    expected = ["id", "name", "phone", "created_at"]
    actual = ["id", "name", "created_at"]
    diff = compare_headers("contact", "csv", expected, actual)
    assert not diff.ok
    assert diff.missing == ["phone"]
    assert diff.extra == []
    summary = diff.summary()
    assert "missing (1): phone" in summary
    assert "extra   (0): -" in summary


def test_diff_reports_extra_field_by_name():
    """An extra column is the dangerous direction: it can leak an internal field."""
    expected = ["id", "name"]
    actual = ["id", "name", "deleted_at"]
    diff = compare_headers("tag", "csv", expected, actual)
    assert not diff.ok
    assert diff.extra == ["deleted_at"]
    assert diff.missing == []
    assert "extra   (1): deleted_at" in diff.summary()


def test_diff_reports_order_mismatch_separately():
    expected = ["id", "name", "created_at"]
    actual = ["id", "created_at", "name"]
    diff = compare_headers("tag", "xlsx", expected, actual)
    assert not diff.ok
    assert diff.missing == [] and diff.extra == []
    # Same field set, different sequence: both moved fields are reported, with
    # the dictionary side and the file side named at each index.
    assert diff.order_mismatch == [
        "position 1: dictionary=name file=created_at",
        "position 2: dictionary=created_at file=name",
    ]
    summary = diff.summary()
    assert "order_mismatch (2)" in summary
    assert "dictionary=name file=created_at" in summary
    assert "dictionary=created_at file=name" in summary


def test_diff_reports_duplicate_column():
    expected = ["id", "name"]
    actual = ["id", "name", "name"]
    diff = compare_headers("tag", "csv", expected, actual)
    assert not diff.ok
    assert diff.duplicate_columns == ["name"]


def test_reverse_control_bom_would_break_a_plain_utf8_reader(full_export):
    """Strip the BOM the crude way and the first header field stops matching."""
    table = full_export.csv_table("company")
    poisoned = [table.bom_trap_header_cell] + table.header[1:]
    assert poisoned[0] != "id"
    diff = compare_headers("company", "csv", table.header, poisoned)
    assert not diff.ok
    assert diff.missing == ["id"]
    assert diff.extra == [poisoned[0]]


def test_loader_strips_bom_so_header_is_clean(full_export):
    for object_name in OBJECTS:
        table = full_export.csv_table(object_name)
        assert table.header[0] == "id"
        assert not any(cell.startswith(chr(0xFEFF)) for cell in table.header)


def test_order_mismatch_is_reported_even_when_a_column_is_missing():
    """Dropping a column must not mask a reorder of the remaining ones."""
    expected = ["id", "name", "phone", "created_at"]
    actual = ["id", "created_at", "phone"]
    diff = compare_headers("contact", "csv", expected, actual)
    assert not diff.ok
    assert diff.missing == ["name"]
    assert diff.extra == []
    # Reported positions are indices inside the shared sequence:
    # shared_expected = [id, phone, created_at] vs shared_actual = [id, created_at, phone].
    assert diff.order_mismatch == [
        "position 1: dictionary=phone file=created_at",
        "position 2: dictionary=created_at file=phone",
    ]

def test_diff_is_available_as_structured_data_not_only_text():
    """A caller can assert on the four difference classes without parsing prose."""
    diff = compare_headers("contact", "csv", ["id", "name", "phone"], ["id", "phone"])
    payload = diff.as_dict()
    assert payload["verdict"] == "FAIL"
    assert payload["missing"] == ["name"]
    assert payload["extra"] == []
    assert payload["duplicate_columns"] == []
    assert isinstance(payload["order_mismatch"], list)

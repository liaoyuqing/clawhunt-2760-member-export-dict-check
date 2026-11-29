"""AC3: non-administrator exports mask the phone middle four digits, and the two
soft-deleted contacts appear nowhere.

Two independent halves. The masking half pins the exact window (positions 4-7)
and proves the rest of the number survives, because "contains an asterisk" also
passes when the whole value collapsed. The soft-delete half searches every file,
not just the contact file: an interaction row referencing a deleted contact
would be just as much of a leak.
"""

from __future__ import annotations

import pytest
from pathlib import Path

from exportkit import MaskSpec, audit_masking, check_masked, load_mask_spec, masking_is_absent

pytestmark = pytest.mark.ac3

SPEC = load_mask_spec(Path(__file__).resolve().parents[1] / "fixtures" / "data_dictionary_v1.json")


def _phone_map(table):
    """contact id -> exported phone for one parsed contact table."""
    header = table.header
    id_idx = header.index("id")
    phone_idx = header.index("phone")
    return {row[id_idx]: row[phone_idx] for row in table.records}


def test_manager_export_is_contact_only(manager_export):
    assert manager_export.scope == "contact"
    assert manager_export.job["objects"] == ["contact"]
    assert manager_export.filenames() == ["contact.csv", "contact.xlsx"]


@pytest.mark.parametrize("fmt", ["csv", "xlsx"])
def test_manager_phones_masked_in_middle_four(manager_export, baseline, fmt):
    table = manager_export.table("contact", fmt)
    originals = {c.id: c.phone for c in baseline["contacts"]}
    pairs = [(row["phone"], originals[row["id"]]) for row in table.as_dicts()]
    result = audit_masking(pairs, SPEC)
    assert result.total == 298
    assert result.failures == [], chr(10).join(result.failures)
    assert result.masked_ok == 298


def test_masked_values_keep_prefix_and_suffix_verbatim(manager_export, baseline):
    originals = {c.id: c.phone for c in baseline["contacts"]}
    phones = _phone_map(manager_export.csv_table("contact"))
    for contact_id, exported in phones.items():
        original = originals[contact_id]
        assert len(exported) == 11
        assert exported[:3] == original[:3]
        assert exported[3:7] == "****"
        assert exported[7:] == original[7:]
        assert exported != original


def test_admin_export_is_not_masked(full_export, baseline):
    """Masking is role-driven: the administrator still gets clear numbers."""
    originals = {c.id: c.phone for c in baseline["contacts"]}
    phones = _phone_map(full_export.csv_table("contact"))
    pairs = [(exported, originals[cid]) for cid, exported in phones.items()]
    assert masking_is_absent(pairs) == []
    assert all("*" not in value for value in phones.values())


def test_same_data_two_roles_differ_only_in_masked_column(full_export, manager_export):
    """Proves masking is a policy applied to one field, not a different data set."""
    admin = full_export.csv_table("contact")
    manager = manager_export.csv_table("contact")
    assert admin.header == manager.header
    assert admin.row_count == manager.row_count
    admin_rows = {row["id"]: row for row in admin.as_dicts()}
    manager_rows = {row["id"]: row for row in manager.as_dicts()}
    assert set(admin_rows) == set(manager_rows)
    differing_columns = set()
    for contact_id, admin_row in admin_rows.items():
        manager_row = manager_rows[contact_id]
        for column in admin.header:
            if admin_row[column] != manager_row[column]:
                differing_columns.add(column)
    assert differing_columns == {"phone"}


def test_soft_deleted_contacts_absent_from_contact_file(full_export, manager_export, baseline):
    deleted_ids = {c.id for c in baseline["soft_deleted_contacts"]}
    assert len(deleted_ids) == 2
    for run in (full_export, manager_export):
        for fmt in ("csv", "xlsx"):
            ids = {row["id"] for row in run.table("contact", fmt).as_dicts()}
            assert not (ids & deleted_ids), (run.scope, fmt, ids & deleted_ids)


def test_soft_deleted_contacts_absent_from_every_file(full_export, baseline):
    """A telephone number in an interaction summary is a leak with no id in it."""
    deleted = baseline["soft_deleted_contacts"]
    for contact in deleted:
        for needle in (contact.id, contact.phone, contact.email, contact.wechat, contact.name):
            for (object_name, fmt), table in sorted(full_export.parsed.items()):
                assert needle not in table.all_cell_text(), (
                    "%s %r leaked into %s.%s" % (contact.id[:8], needle, object_name, fmt)
                )


def test_contact_count_is_two_short_of_the_table(full_export, baseline):
    """The 2 deleted rows are the only difference between the table and the export."""
    table_rows = len(baseline["contacts"])
    exported = full_export.csv_table("contact").row_count
    assert table_rows == 300
    assert table_rows - exported == 2


def test_reverse_control_weak_assertion_would_pass_a_broken_mask():
    """A collapsed mask ("***") must fail; proves the check is not vacuous."""
    original = "13800130001"
    broken_variants = {
        "***": "whole value replaced",
        "138********": "trailing digits masked instead of middle",
        "13800130001": "no masking at all",
        "1380013****": "wrong window",
    }
    for value, why in broken_variants.items():
        assert check_masked(value, original, SPEC) != [], why
        assert "*" in value or value == original, why
    assert check_masked("138****0001", original, SPEC) == []


def test_manager_cannot_start_a_full_export(client, manager_headers):
    """The 403 is what keeps unmasked contact data out of a manager export."""
    response = client.post("/admin/export", json={"scope": "all"}, headers=manager_headers)
    assert response.status_code == 403
    assert "administrator" in response.json()["error"]["detail"]


def test_viewer_cannot_export_contacts(client, viewer_headers):
    response = client.post("/admin/export", json={"scope": "contact"}, headers=viewer_headers)
    assert response.status_code == 403

def test_mask_window_comes_from_the_dictionary_not_the_code():
    """AC3's window is the dictionary's, so moving it there moves the assertions."""
    assert SPEC.positions == (4, 5, 6, 7)
    assert SPEC.char == "*"
    assert SPEC.masked_value == "****"
    assert (SPEC.start, SPEC.stop) == (3, 7)


def test_a_different_declared_window_is_honoured():
    """Prove the check is parameterised: hide positions 8-11 and it flips verdicts."""
    moved = MaskSpec(positions=(8, 9, 10, 11), char="#")
    original = "13800130001"
    shifted = "1380013####"
    assert check_masked(shifted, original, moved) == []
    assert check_masked("138****0001", original, moved) != []


def test_manager_export_keeps_every_other_contact_field_intact(full_export, manager_export):
    """Only the phone column may differ: same rows, same ids, same people."""
    admin = full_export.csv_table("contact")
    manager = manager_export.csv_table("contact")
    assert admin.header == manager.header
    admin_rows = admin.as_dicts()
    manager_rows = manager.as_dicts()
    assert [row["id"] for row in admin_rows] == [row["id"] for row in manager_rows]
    differing = {
        column
        for left, right in zip(admin_rows, manager_rows)
        for column in admin.header
        if left[column] != right[column]
    }
    assert differing == {"phone"}

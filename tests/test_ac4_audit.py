"""AC4: each export writes exactly one audit record carrying operator, scope and
file row counts.

Counting records is trivial and proves nothing; two blank records also count as
two. Every field is therefore bound to the export it describes, and the row
counts are taken from the downloaded artifacts rather than from the job summary.
"""

from __future__ import annotations

import pytest

from exportkit import check_export_audit, check_two_exports

pytestmark = pytest.mark.ac4


def _add_seconds(stamp: str, seconds: int) -> str:
    """Shift an ISO-8601 UTC stamp, keeping the same format as the service."""
    from datetime import datetime, timedelta, timezone

    parsed = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
    return (parsed + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def test_two_exports_produce_exactly_two_audit_records(audit_records):
    assert len(audit_records) == 2, [r["export_id"] for r in audit_records]
    assert {r["action"] for r in audit_records} == {"export"}


def test_admin_export_audit_record(full_export, audit_records):
    expected_rows = full_export.row_counts_from_files()
    check = check_export_audit(
        audit_records,
        operator=full_export.operator,
        scope="all",
        expected_file_rows=expected_rows,
        export_id=full_export.export_id,
        not_before=full_export.requested_at,
    )
    assert check.ok, chr(10).join(check.problems)
    assert check.inspected == 1


def test_manager_export_audit_record(manager_export, audit_records):
    expected_rows = manager_export.row_counts_from_files()
    check = check_export_audit(
        audit_records,
        operator=manager_export.operator,
        scope="contact",
        expected_file_rows=expected_rows,
        export_id=manager_export.export_id,
        not_before=manager_export.requested_at,
    )
    assert check.ok, chr(10).join(check.problems)
    assert check.inspected == 1


def test_two_records_are_distinguishable(full_export, manager_export, audit_records):
    check = check_two_exports(audit_records, full_export.export_id, manager_export.export_id)
    assert check.ok, chr(10).join(check.problems)
    by_export = {r["export_id"]: r for r in audit_records}
    admin_record = by_export[full_export.export_id]
    manager_record = by_export[manager_export.export_id]
    assert admin_record["operator"] == "admin@member-space.test"
    assert manager_record["operator"] == "manager@member-space.test"
    assert admin_record["operator_role"] == "org_admin"
    assert manager_record["operator_role"] == "member_manager"
    assert admin_record["scope"] == "all"
    assert manager_record["scope"] == "contact"
    assert admin_record["row_count"] == sum(full_export.row_counts_from_files().values())
    assert manager_record["row_count"] == 298


def test_audit_row_counts_equal_downloaded_artifacts(full_export, manager_export, audit_records):
    """The most valuable assertion: the log records what was written, not what was planned."""
    by_export = {r["export_id"]: r for r in audit_records}
    for run in (full_export, manager_export):
        record = by_export[run.export_id]
        for object_name, count in run.row_counts_from_files().items():
            assert record["file_rows"][object_name] == count, (run.scope, object_name)


def test_audit_timestamps_follow_the_export_request(full_export, manager_export, audit_records):
    by_export = {r["export_id"]: r for r in audit_records}
    for run in (full_export, manager_export):
        stamped = by_export[run.export_id]["created_at"]
        assert stamped >= run.requested_at, (stamped, run.requested_at)
    assert (
        by_export[full_export.export_id]["created_at"]
        < by_export[manager_export.export_id]["created_at"]
    )


def test_audit_timestamp_is_bracketed_by_the_job(full_export, manager_export, audit_records):
    """Not "after the request" alone: the record must sit inside the job's own window.

    A bare lower bound only proves the log entry is not older than the request.
    Bracketing it with the job's finish time also catches a record written at
    query time, or one carrying a stale clock - the exact failure a lower bound
    lets through.
    """
    by_export = {r["export_id"]: r for r in audit_records}
    problems = []
    for run in (full_export, manager_export):
        record = by_export[run.export_id]
        requested = run.requested_at
        finished = run.job["finished_at"]
        stamped = record["created_at"]
        if stamped < requested:
            problems.append("%s: %s precedes the request %s" % (run.scope, stamped, requested))
        if stamped < finished:
            problems.append("%s: %s precedes the job finish %s" % (run.scope, stamped, finished))
        # Written when the files are sealed, so it can only trail the finish by a moment.
        if stamped > _add_seconds(finished, 30):
            problems.append("%s: %s trails the job finish %s by more than 30s" % (run.scope, stamped, finished))
    assert problems == [], chr(10).join(problems)


def test_audit_file_rows_are_recomputed_from_the_artifacts(full_export, manager_export, audit_records):
    """file_rows must equal the row counts of the files actually downloaded.

    The counts are recomputed from the CSV bytes and from the xlsx bytes
    separately; a record that copied the planned counts, or that counted only
    one of the two formats, disagrees with at least one of them.
    """
    by_export = {r["export_id"]: r for r in audit_records}
    problems = []
    for run in (full_export, manager_export):
        record = by_export[run.export_id]
        for object_name in run.job["objects"]:
            csv_rows = run.csv_table(object_name).row_count
            xlsx_rows = run.xlsx_table(object_name).row_count
            recorded = record["file_rows"].get(object_name)
            if recorded != csv_rows or recorded != xlsx_rows:
                problems.append(
                    "%s/%s: audit=%r csv=%d xlsx=%d"
                    % (run.scope, object_name, recorded, csv_rows, xlsx_rows)
                )
        total = sum(run.csv_table(name).row_count for name in run.job["objects"])
        if record["row_count"] != total:
            problems.append("%s: row_count %d != %d" % (run.scope, record["row_count"], total))
    assert problems == [], chr(10).join(problems)

def test_audit_is_read_through_the_log_interface(client, admin_headers, audit_records):
    """The records above came from the audit endpoint, not from a database read."""
    response = client.get("/api/v1/audit/logs?action=export", headers=admin_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == len(audit_records) == 2
    assert all("file_rows" in item for item in body["items"])


def test_audit_query_requires_administrator(client, manager_headers):
    response = client.get("/api/v1/audit/logs?action=export", headers=manager_headers)
    assert response.status_code == 403


def test_no_duplicate_write_for_one_export(audit_records, full_export):
    same = [r for r in audit_records if r["export_id"] == full_export.export_id]
    assert len(same) == 1
    assert same[0]["status"] == "succeeded"
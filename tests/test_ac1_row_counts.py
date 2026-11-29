"""AC1: the four files carry the same row counts as the interface statistics.

Compared three ways per object - CSV, xlsx, and the statistics endpoint -
because any two-way comparison leaves a hole. The reductions are also checked
against reverse controls that prove the traps exist in this very dataset, so a
"green" run cannot be green merely because the data is too easy.
"""

from __future__ import annotations

import pytest

from exportkit import naive_split_count, reconcile, read_csv_table

pytestmark = pytest.mark.ac1

OBJECTS = ["company", "contact", "tag", "interaction"]


def test_full_export_produces_four_objects_in_two_formats(full_export):
    assert full_export.scope == "all"
    assert sorted(full_export.job["objects"]) == sorted(OBJECTS)
    assert full_export.filenames() == sorted(
        [name + ".csv" for name in OBJECTS] + [name + ".xlsx" for name in OBJECTS]
    )
    assert len(full_export.files) == 8


@pytest.mark.parametrize("object_name", OBJECTS)
def test_row_count_matches_statistics_per_object(client, admin_headers, full_export, object_name):
    statistics = client.get(
        "/api/v1/export/statistics?scope=all", headers=admin_headers
    )
    assert statistics.status_code == 200, statistics.text
    body = statistics.json()
    assert body["filter"] == "deleted_at IS NULL"
    api_count = body["counts"][object_name]

    report = reconcile(
        object_name,
        api_count,
        full_export.csv_table(object_name),
        full_export.xlsx_table(object_name),
    )
    assert report.ok, chr(10).join([report.line()] + report.mismatches)
    assert report.csv_rows == api_count == report.xlsx_rows


def test_job_reported_row_counts_match_downloaded_files(full_export):
    """The job summary must not be computed from a plan; it must match the bytes."""
    from_files = full_export.row_counts_from_files()
    assert from_files == full_export.job["row_counts"]
    for entry in full_export.job["files"]:
        expected = from_files[entry["object"]]
        assert entry["rows"] == expected, (entry, expected)


def test_csv_and_xlsx_agree_record_by_record(full_export):
    """Not just the same length: the same content, row by row and column by column."""
    for object_name in OBJECTS:
        csv_table = full_export.csv_table(object_name)
        xlsx_table = full_export.xlsx_table(object_name)
        assert csv_table.header == xlsx_table.header
        assert csv_table.row_count == xlsx_table.row_count
        for idx, (csv_row, xlsx_row) in enumerate(
            zip(csv_table.records, xlsx_table.records)
        ):
            assert csv_row == xlsx_row, "row %d differs in %s" % (idx + 2, object_name)


def test_every_file_row_count_equals_the_statistics_endpoint(client, admin_headers, full_export):
    """The literal AC1 sentence, checked per file rather than only in aggregate.

    Four numbers are compared for each object: the statistics endpoint, the
    per-file row count recorded on the job, the CSV body, and the xlsx body.
    A failure names the object and which of the four disagreed, so the report
    says where the mismatch is instead of only that something is off.
    """
    statistics = client.get("/api/v1/export/statistics?scope=all", headers=admin_headers)
    assert statistics.status_code == 200, statistics.text
    api_counts = statistics.json()["counts"]
    job_rows = {entry["object"]: entry["rows"] for entry in full_export.job["files"]}

    disagreements = []
    for object_name in OBJECTS:
        from_api = api_counts[object_name]
        from_job = job_rows[object_name]
        from_csv = full_export.csv_table(object_name).row_count
        from_xlsx = full_export.xlsx_table(object_name).row_count
        if not (from_api == from_job == from_csv == from_xlsx):
            disagreements.append(
                "%s: statistics=%d job=%d csv=%d xlsx=%d"
                % (object_name, from_api, from_job, from_csv, from_xlsx)
            )
    assert disagreements == [], chr(10).join(disagreements)


def test_csv_data_rows_exclude_the_header_on_every_object(full_export):
    """Header is not a data row; an off-by-one here is the classic AC1 slip."""
    for object_name in OBJECTS:
        table = full_export.csv_table(object_name)
        assert table.row_count == len(table.records)
        assert table.physical_lines == table.row_count + 1 + sum(
            1 for row in table.records if chr(10) in "".join(row)
        ), object_name

def test_expected_volumes_for_the_baseline_scenario(full_export, baseline):
    counts = full_export.row_counts_from_files()
    assert counts["company"] == len(baseline["companies"])
    assert counts["tag"] == len(baseline["tags"])
    assert counts["interaction"] == len(baseline["interactions"])
    # Contacts is the interesting one: the table holds 300 rows, the export 298.
    assert counts["contact"] == len(baseline["contacts"]) - len(
        baseline["soft_deleted_contacts"]
    )
    assert counts["contact"] == 298


def test_parsing_self_check_passes_for_every_artifact(full_export):
    """A mismatch here would be a parsing bug, not a product bug - fail loudly."""
    problems: list[str] = []
    for (object_name, fmt), table in sorted(full_export.parsed.items()):
        for problem in table.self_check():
            problems.append("%s.%s: %s" % (object_name, fmt, problem))
    assert problems == [], chr(10).join(problems)


def test_reverse_control_naive_line_count_is_wrong(full_export, tmp_path):
    """Prove the trap is real by measuring it, not by asserting the data is hard.

    Every interaction summary carries one line break, so the physical line count
    of interaction.csv is records + records + 1. A line-splitter therefore reports
    roughly double the true row count, which is the honest signature of the trap:
    the control is only meaningful when the measured gap is non-zero.
    """
    target = tmp_path / "interaction.csv"
    target.write_bytes(full_export.files[("interaction", "csv")])
    table = read_csv_table(target)
    naive = naive_split_count(target) - 1  # minus the header line
    records = table.row_count
    embedded = sum(
        1 for row in table.records if chr(10) in "".join(row)
    )
    assert embedded == records == 400
    assert naive != records, "the dataset no longer exercises embedded line breaks"
    assert naive == records + embedded, (naive, records, embedded)


def test_reverse_control_bom_is_actually_present(full_export):
    """The BOM that AC2 must strip is really in the bytes, not assumed."""
    for object_name in OBJECTS:
        payload = full_export.files[(object_name, "csv")]
        assert payload.startswith(b"\xef\xbb\xbf"), object_name
        table = full_export.csv_table(object_name)
        assert table.bom_present is True
        assert table.bom_trap_header_cell.startswith(chr(0xFEFF)), (
            "plain utf-8 decoding should leak the BOM into the first header cell"
        )
        assert table.header[0] == "id"
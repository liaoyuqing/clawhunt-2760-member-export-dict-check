"""Reproducibility: the baseline is generated, not stored, and it is deterministic.

The reviewer question this file answers: "can someone else get exactly these numbers
without hidden state?" Yes - the scenario is built from constants only (fixed UUIDs
derived from integers, one fixed base timestamp, ordered loops, no random module and
no clock reads), so two independent processes must produce byte-identical exports.
"""

from __future__ import annotations

import pathlib

import pytest

from app import store
from tests.conftest import poll_until_done

pytestmark = pytest.mark.repro

ROOT = pathlib.Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "fixtures" / "baseline_manifest.json"
OBJECTS = ["company", "contact", "tag", "interaction"]


def test_baseline_counts_are_pinned_constants():
    """The published numbers come from these constants, not from a fixture file."""
    data = store.build_baseline()
    assert len(data["companies"]) == 100
    assert len(data["contacts"]) == 300
    assert len(data["soft_deleted_contacts"]) == 2
    assert len(data["tags"]) == 12
    assert len(data["interactions"]) == 400


def test_baseline_manifest_matches_generated_scenario():
    """fixtures/baseline_manifest.json is regenerable, and this keeps it honest."""
    import json

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    data = store.build_baseline()
    assert manifest["generator"] == "app/store.py::build_baseline"
    assert manifest["random_seed_required"] is False
    assert manifest["table_rows"]["company"] == len(data["companies"])
    assert manifest["table_rows"]["contact"] == len(data["contacts"])
    assert manifest["table_rows"]["tag"] == len(data["tags"])
    assert manifest["table_rows"]["interaction"] == len(data["interactions"])
    assert manifest["soft_deleted_contacts"] == len(data["soft_deleted_contacts"])
    assert manifest["export_rows"]["contact"] == len(data["contacts"]) - len(
        data["soft_deleted_contacts"]
    )


def test_scenario_construction_has_no_randomness_or_clock_reads():
    """Guard the generator itself: no random module, no datetime.now in the data path."""
    source = (ROOT / "app" / "store.py").read_text(encoding="utf-8")
    assert "import random" not in source
    assert "random." not in source
    assert "datetime.now" not in source
    assert "time.time" not in source
    assert "BASE_TIME = datetime(2026, 11, 2, 9, 0" in source


def test_two_independent_runs_produce_identical_csv_bytes(client, admin_headers):
    """Two runs, same bytes: CSV is compared byte for byte, xlsx cell for cell.

    CSV is the strict case - it is a plain byte stream, so anything that varies
    between runs (a clock read, a counter, a dict order) shows up immediately.
    An xlsx is a zip container and its entries carry the writer's local
    timestamp, so the honest comparison there is decoded cell content, which is
    what the assertion below does; container bytes are not claimed to be equal.
    """
    from tests.conftest import parse_payload

    runs = []
    for _ in range(2):
        started = client.post("/admin/export", json={"scope": "all"}, headers=admin_headers)
        assert started.status_code == 200, started.text
        job_id = started.json()["job_id"]
        body = poll_until_done(client, job_id)
        files = {}
        for entry in body["files"]:
            downloaded = client.get(
                "/admin/export/" + job_id + "/files/" + entry["filename"]
            )
            assert downloaded.status_code == 200
            files[(entry["object"], entry["format"])] = downloaded.content
        runs.append((body["row_counts"], files))

    first_counts, first_files = runs[0]
    second_counts, second_files = runs[1]
    assert first_counts == second_counts
    assert sorted(first_files) == sorted(second_files)

    for (object_name, fmt), payload in sorted(first_files.items()):
        other = second_files[(object_name, fmt)]
        if fmt == "csv":
            assert payload == other, "%s.csv differs between runs" % object_name
            continue
        left = parse_payload(payload, object_name, "xlsx")
        right = parse_payload(other, object_name, "xlsx")
        assert left.header == right.header
        assert left.records == right.records, "%s.xlsx content differs" % object_name

@pytest.mark.parametrize("object_name", OBJECTS)
def test_export_rows_are_derived_from_the_scenario(client, admin_headers, object_name):
    data = store.build_baseline()
    started = client.post("/admin/export", json={"scope": "all"}, headers=admin_headers)
    job_id = started.json()["job_id"]
    body = poll_until_done(client, job_id)
    live = {
        "company": len(data["companies"]),
        "contact": len(data["contacts"]) - len(data["soft_deleted_contacts"]),
        "tag": len(data["tags"]),
        "interaction": len(data["interactions"]),
    }
    assert body["row_counts"][object_name] == live[object_name]
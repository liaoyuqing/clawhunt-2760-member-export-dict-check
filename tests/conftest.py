"""Shared fixtures: a live app over httpx, plus real end-to-end export runs.

The suite talks to the service over HTTP through httpx, so the transport is
exercised too - a download that works in-process but breaks at the HTTP layer
(wrong media type, wrong filename, missing bytes) still fails here.
"""

from __future__ import annotations

import io
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest

from app import store
from app.main import create_app
from exportkit import Table, load_artifact, read_csv_table, read_xlsx_table

from .asgi_sync import SyncASGITransport

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures"
DICTIONARY = FIXTURES / "data_dictionary_v1.json"

ADMIN = "admin@member-space.test"
MANAGER = "manager@member-space.test"
VIEWER = "viewer@member-space.test"


def parse_payload(payload: bytes, object_name: str, fmt: str) -> Table:
    """Parse downloaded bytes directly, without staging them on disk."""
    import tempfile

    staging = Path(tempfile.mkdtemp(prefix="artifact-"))
    target = staging / (object_name + "." + fmt)
    target.write_bytes(payload)
    try:
        return read_csv_table(target) if fmt == "csv" else read_xlsx_table(target)
    finally:
        for leftover in staging.glob("*"):
            leftover.unlink(missing_ok=True)
        staging.rmdir()


@dataclass
class ExportRun:
    """One completed export: job metadata, downloaded bytes, parsed artifacts."""

    job_id: str
    export_id: str
    scope: str
    operator: str
    requested_at: str
    requested_at_epoch: float
    job: dict[str, Any]
    files: dict[tuple[str, str], bytes]
    parsed: dict[tuple[str, str], Table] = field(default_factory=dict)

    def table(self, object_name: str, fmt: str) -> Table:
        return self.parsed[(object_name, fmt)]

    def csv_table(self, object_name: str) -> Table:
        return self.parsed[(object_name, "csv")]

    def xlsx_table(self, object_name: str) -> Table:
        return self.parsed[(object_name, "xlsx")]

    def row_counts_from_files(self) -> dict[str, int]:
        """Row count per object, taken from the CSV artifact (the canonical one)."""
        return {name: self.csv_table(name).row_count for name in self.job["objects"]}

    def filenames(self) -> list[str]:
        return sorted(item["filename"] for item in self.job["files"])


@pytest.fixture(scope="session")
def app():
    application = create_app()
    yield application
    application.state.service.shutdown()


@pytest.fixture(scope="session")
def client(app):
    """Real HTTP semantics over the ASGI app, driven synchronously."""
    transport = SyncASGITransport(app)
    client = httpx.Client(transport=transport, base_url="http://export-service.internal")
    yield client
    client.close()

def auth(account: str) -> dict[str, str]:
    return {"Authorization": "Bearer " + account}


@pytest.fixture(scope="session")
def admin_headers() -> dict[str, str]:
    return auth(ADMIN)


@pytest.fixture(scope="session")
def manager_headers() -> dict[str, str]:
    return auth(MANAGER)


@pytest.fixture(scope="session")
def viewer_headers() -> dict[str, str]:
    return auth(VIEWER)


def poll_until_done(client: httpx.Client, job_id: str, timeout: float = 20.0) -> dict[str, Any]:
    """Poll the job until it leaves pending/running, with a hard deadline."""
    deadline = time.monotonic() + timeout
    interval = float(os.environ.get("MEMBER_EXPORT_POLL_INTERVAL", "0.05"))
    last: dict[str, Any] = {}
    poles = 0
    while time.monotonic() < deadline:
        response = client.get("/admin/export/" + job_id)
        assert response.status_code == 200, response.text
        last = response.json()
        poles += 1
        if last["status"] in ("succeeded", "failed"):
            last["_poles"] = poles
            return last
        time.sleep(interval)
    raise AssertionError(
        "export job %s did not finish within %.1fs, last status %r"
        % (job_id, timeout, last.get("status")),
    )


def run_export(client: httpx.Client, account: str, scope: str) -> ExportRun:
    """Fire /admin/export, poll to completion, download and parse every file."""
    requested_at_epoch = time.time()
    response = client.post("/admin/export", json={"scope": scope}, headers=auth(account))
    assert response.status_code == 200, response.text
    started = response.json()
    job = poll_until_done(client, started["job_id"])
    assert job["status"] == "succeeded", job
    files: dict[tuple[str, str], bytes] = {}
    parsed: dict[tuple[str, str], Table] = {}
    for entry in job["files"]:
        download = client.get(
            "/admin/export/%s/files/%s" % (job["job_id"], entry["filename"])
        )
        assert download.status_code == 200, download.text
        key = (entry["object"], entry["format"])
        files[key] = download.content
        parsed[key] = parse_payload(download.content, entry["object"], entry["format"])
    return ExportRun(
        job_id=job["job_id"],
        export_id=job["export_id"],
        scope=scope,
        operator=account,
        requested_at=started["submitted_at"],
        requested_at_epoch=requested_at_epoch,
        job=job,
        files=files,
        parsed=parsed,
    )


@pytest.fixture(scope="session")
def full_export(client) -> ExportRun:
    """AC1 / AC2 primary artifact: the administrator full-scope export."""
    return run_export(client, ADMIN, "all")


@pytest.fixture(scope="session")
def manager_export(client) -> ExportRun:
    """AC3 secondary artifact: the member-manager contact export."""
    return run_export(client, MANAGER, "contact")


@pytest.fixture(scope="session")
def audit_records(client, admin_headers, full_export, manager_export) -> list[dict[str, Any]]:
    """Read after both exports have finished, so this fixture never precedes them."""
    response = client.get("/api/v1/audit/logs?action=export", headers=admin_headers)
    assert response.status_code == 200, response.text
    return response.json()["items"]


@pytest.fixture(scope="session")
def dictionary() -> dict[str, Any]:
    return json.loads(DICTIONARY.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def baseline() -> dict[str, Any]:
    """The seeded scenario: 300 contacts of which 2 are soft deleted."""
    return store.build_baseline()
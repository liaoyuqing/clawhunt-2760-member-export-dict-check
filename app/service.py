"""Export service under test: full-scope export job, file writers, masking, audit.

This is the system the regression suite exercises. It is a working reference
implementation of /admin/export so the suite can run end to end before
S2-CRM / S2-IAM / S2-AUDIT land; the stub boundaries are documented in README.
"""

from __future__ import annotations

import csv
import io
import json
import os
import shutil
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from openpyxl import Workbook

from . import store

# ---------------------------------------------------------------------------
# Export schema (column order is part of the contract)
# ---------------------------------------------------------------------------

EXPORT_COLUMNS: dict[str, list[str]] = {
    "company": [
        "id",
        "name",
        "unified_social_credit_code",
        "industry",
        "member_level",
        "city",
        "contact_count",
        "interaction_count",
        "created_at",
        "updated_at",
    ],
    "contact": [
        "id",
        "company_id",
        "name",
        "title",
        "phone",
        "email",
        "wechat",
        "is_primary",
        "created_at",
        "updated_at",
    ],
    "tag": ["id", "name", "category", "color", "company_count", "created_at"],
    "interaction": [
        "id",
        "company_id",
        "contact_id",
        "channel",
        "subject",
        "occurred_at",
        "duration_minutes",
        "summary",
        "created_at",
    ],
}

OBJECT_LABELS = {
    "company": "企业",
    "contact": "联系人",
    "tag": "标签",
    "interaction": "互动",
}

FORMATS = ("csv", "xlsx")

DICTIONARY_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "data_dictionary_v1.json"


def _load_masking_contract() -> dict[str, Any]:
    """Read contact.masking from the data dictionary: the single source of truth.

    The product does not get to invent the masked window, the mask character or
    the role exemption - all three are declared in fixtures/data_dictionary_v1.json
    next to the field list, and this service derives them from there so the two
    can never drift apart unnoticed.
    """
    payload = json.loads(DICTIONARY_PATH.read_text(encoding="utf-8"))
    spec = payload["objects"]["contact"]["masking"]
    positions = tuple(int(position) for position in spec["mask_positions"])
    if not positions:
        raise RuntimeError("dictionary declares an empty mask_positions list")
    return {
        "positions": positions,
        "char": str(spec["mask_char"]),
        "cleartext_roles": tuple(str(role) for role in spec["role_excluded_from_cleartext"]),
    }


MASKING = _load_masking_contract()
MASK_POSITIONS: tuple[int, ...] = MASKING["positions"]
MASK_CHAR: str = MASKING["char"]
CLEARTEXT_ROLES: tuple[str, ...] = MASKING["cleartext_roles"]
PHONE_MASK = MASK_CHAR * len(MASK_POSITIONS)


def mask_phone(phone: str) -> str:
    """Mask the dictionary-declared window of an 11-digit mainland number."""
    if not phone or len(phone) != 11:
        return phone
    start, stop = min(MASK_POSITIONS) - 1, max(MASK_POSITIONS)
    return phone[:start] + PHONE_MASK + phone[stop:]


FORMULA_LEAD_CHARS = ("=", "+", "-", "@", "\t", "\r")


def _defuse(text: str) -> str:
    """Neutralise spreadsheet formula injection in a text cell.

    A cell whose first non-space character is one of = + - @ (or a control lead
    such as tab/carriage return) is treated as a formula by Excel and by most
    spreadsheet importers, including the pipe trick that runs a shell command.
    Prefixing a single quote keeps the visible text intact while forcing the
    importer to read the cell as a literal. Numeric and empty values are left
    untouched so a numeric column never turns into text.
    """
    stripped = text.lstrip(" ")
    if not stripped:
        return text
    if stripped[0] in FORMULA_LEAD_CHARS:
        return "'" + text
    return text


def _cell(value: Any) -> str:
    """Canonical string form for one cell, identical for CSV and xlsx."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, (int, float)):
        return str(value)
    return _defuse(str(value))


def live_rows(object_name: str, data: dict[str, Any]) -> list[dict[str, Any]]:
    """Rows for one object, always filtered by deleted_at IS NULL."""
    return [row for row in data[_table(object_name)] if row.deleted_at is None]


def _table(object_name: str) -> str:
    return {
        "company": "companies",
        "contact": "contacts",
        "tag": "tags",
        "interaction": "interactions",
    }[object_name]


@dataclass
class AuditRecord:
    id: str
    action: str
    operator: str
    operator_role: str
    scope: str
    objects: list[str]
    formats: list[str]
    file_rows: dict[str, int]
    row_count: int
    export_id: str
    status: str
    created_at: datetime


@dataclass
class ExportJob:
    job_id: str
    export_id: str
    account: str
    role: str
    scope: str
    objects: list[str]
    status: str = "pending"
    files: list[dict[str, Any]] = field(default_factory=list)
    row_counts: dict[str, int] = field(default_factory=dict)
    error: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    finished_at: datetime | None = None
    directory: str = ""


class ExportService:
    """In-memory job store plus files on disk, mirroring the real endpoint shape."""

    def __init__(self, tmp_root: str | None = None) -> None:
        self.data = store.build_baseline()
        self.jobs: dict[str, ExportJob] = {}
        self.audit: list[AuditRecord] = []
        self._lock = threading.Lock()
        self._tmp_root = tmp_root or os.environ.get("MEMBER_EXPORT_TMP_DIR") or tempfile.mkdtemp(
            prefix="member-export-"
        )
        Path(self._tmp_root).mkdir(parents=True, exist_ok=True)

    # -- lifecycle ---------------------------------------------------------
    def shutdown(self) -> None:
        shutil.rmtree(self._tmp_root, ignore_errors=True)

    def create_job(self, account: store.Account, scope: str) -> ExportJob:
        if scope == "all":
            objects = ["company", "contact", "tag", "interaction"]
        elif scope == "contact":
            objects = ["contact"]
        else:
            raise ValueError(f"unsupported scope: {scope}")

        job = ExportJob(
            job_id=str(uuid.uuid4()),
            export_id="exp-" + uuid.uuid4().hex[:12],
            account=account.username,
            role=account.role,
            scope=scope,
            objects=objects,
            directory=os.path.join(self._tmp_root, "job-" + uuid.uuid4().hex[:8]),
        )
        with self._lock:
            self.jobs[job.job_id] = job
        threading.Thread(target=self._run_job, args=(job,), daemon=True).start()
        return job

    def _run_job(self, job: ExportJob) -> None:
        job.status = "running"
        try:
            time.sleep(float(os.environ.get("MEMBER_EXPORT_JOB_DELAY", "0.12")))
            os.makedirs(job.directory, exist_ok=True)
            masked = job.role not in CLEARTEXT_ROLES
            files: list[dict[str, Any]] = []
            row_counts: dict[str, int] = {}
            for object_name in job.objects:
                rows = live_rows(object_name, self.data)
                columns = EXPORT_COLUMNS[object_name]
                payload = [
                    {col: self._value(object_name, row, col, masked) for col in columns}
                    for row in rows
                ]
                row_counts[object_name] = len(payload)
                for fmt in FORMATS:
                    path = os.path.join(job.directory, f"{object_name}.{fmt}")
                    if fmt == "csv":
                        write_csv(path, columns, payload)
                    else:
                        write_xlsx(path, columns, payload)
                    files.append(
                        {
                            "object": object_name,
                            "format": fmt,
                            "filename": os.path.basename(path),
                            "rows": len(payload),
                            "bytes": os.path.getsize(path),
                        }
                    )
            job.files = files
            job.row_counts = row_counts
            job.finished_at = datetime.now(timezone.utc)
            self._write_audit(job, row_counts)
            job.status = "succeeded"
        except Exception as exc:  # pragma: no cover - defensive branch
            job.error = f"{type(exc).__name__}: {exc}"
            job.status = "failed"

    def _value(self, object_name: str, row: Any, column: str, masked: bool) -> Any:
        value = getattr(row, column)
        if object_name == "contact" and column == "phone" and masked:
            return mask_phone(value)
        return value

    def _write_audit(self, job: ExportJob, row_counts: dict[str, int]) -> None:
        record = AuditRecord(
            id=str(uuid.uuid4()),
            action="export",
            operator=job.account,
            operator_role=job.role,
            scope=job.scope,
            objects=list(job.objects),
            formats=list(FORMATS),
            file_rows=dict(row_counts),
            row_count=sum(row_counts.values()),
            export_id=job.export_id,
            status="succeeded",
            created_at=datetime.now(timezone.utc),
        )
        with self._lock:
            self.audit.append(record)

    # -- read side ---------------------------------------------------------
    def statistics(self, scope: str = "all") -> dict[str, int]:
        """Counts exposed by the export interface, sharing the soft-delete filter."""
        names = (
            ["company", "contact", "tag", "interaction"]
            if scope == "all"
            else ["contact"]
        )
        return {name: len(live_rows(name, self.data)) for name in names}

    def raw_table_counts(self) -> dict[str, int]:
        """Unfiltered table counts, exposed only so the report can prove the filter.

        Deliberately NOT wired to any exporter: it documents that contact has
        SOFT_DELETED_CONTACT_COUNT more rows than the export will ever show.
        """
        return {
            "company": len(self.data["companies"]),
            "contact": len(self.data["contacts"]),
            "tag": len(self.data["tags"]),
            "interaction": len(self.data["interactions"]),
        }

    def audit_records(self) -> list[dict[str, Any]]:
        with self._lock:
            records = list(self.audit)
        return [
            {
                "id": r.id,
                "action": r.action,
                "operator": r.operator,
                "operator_role": r.operator_role,
                "scope": r.scope,
                "objects": r.objects,
                "formats": r.formats,
                "file_rows": r.file_rows,
                "row_count": r.row_count,
                "export_id": r.export_id,
                "status": r.status,
                "created_at": r.created_at.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            }
            for r in records
        ]


def write_csv(path: str, columns: Iterable[str], rows: list[dict[str, Any]]) -> None:
    """UTF-8 with BOM, csv module quoting, CRLF. Never built by string concat."""
    columns = list(columns)
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([_cell(row.get(col)) for col in columns])


def write_xlsx(path: str, columns: Iterable[str], rows: list[dict[str, Any]]) -> None:
    columns = list(columns)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "export"
    sheet.append(columns)
    for row in rows:
        sheet.append([_cell(row.get(col)) for col in columns])
    workbook.save(path)


def read_csv_bytes(payload: bytes) -> tuple[list[str], list[list[str]]]:
    """Decode a downloaded CSV: BOM stripped by codec, rows split by csv module."""
    text = io.TextIOWrapper(io.BytesIO(payload), encoding="utf-8-sig", newline="")
    reader = csv.reader(text)
    rows = [row for row in reader]
    if not rows:
        return [], []
    return rows[0], rows[1:]
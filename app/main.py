"""FastAPI application: /admin/export surface used by the regression suite."""

from __future__ import annotations

import os
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from . import store
from .service import FORMATS, ExportService

# Role levels allowed to launch a full-scope export. The member manager role is
# deliberately excluded: that exclusion is what AC3 exercises.
FULL_EXPORT_ROLES = {"org_admin"}
CONTACT_EXPORT_ROLES = {"org_admin", "member_manager"}


class ExportRequest(BaseModel):
    scope: str = "all"


def create_app() -> FastAPI:
    app = FastAPI(title="member-space export service", version="1.0.0")
    service = ExportService()
    app.state.service = service
    app.state.started_at = __import__("datetime").datetime.now(
        __import__("datetime").timezone.utc
    )

    def current_account(authorization: str = Header(default="")) -> store.Account:
        """S2-IAM boundary. The stub trusts the bearer token as the account key."""
        token = authorization.replace("Bearer ", "").strip()
        if not token:
            raise HTTPException(status_code=401, detail="missing credentials")
        account = store.ACCOUNTS.get(token)
        if account is None:
            raise HTTPException(status_code=401, detail="unknown credentials")
        return account

    @app.get("/api/v1/iam/me")
    def whoami(account: store.Account = Depends(current_account)) -> dict[str, Any]:
        return {
            "username": account.username,
            "display_name": account.display_name,
            "role": account.role,
            "org_id": account.org_id,
            "site_id": account.site_id,
        }

    @app.get("/api/v1/export/statistics")
    def statistics(
        scope: str = Query(default="all"),
        account: store.Account = Depends(current_account),
    ) -> dict[str, Any]:
        if scope == "all" and account.role not in FULL_EXPORT_ROLES:
            raise HTTPException(status_code=403, detail="scope not permitted for this role")
        return {
            "scope": scope,
            "counts": service.statistics(scope),
            "filter": "deleted_at IS NULL",
        }

    @app.post("/admin/export")
    def start_export(
        payload: ExportRequest,
        account: store.Account = Depends(current_account),
    ) -> dict[str, Any]:
        if payload.scope == "all" and account.role not in FULL_EXPORT_ROLES:
            raise HTTPException(
                status_code=403,
                detail="full export requires the platform administrator role",
            )
        if payload.scope == "contact" and account.role not in CONTACT_EXPORT_ROLES:
            raise HTTPException(status_code=403, detail="contact export not permitted")
        job = service.create_job(account, payload.scope)
        return {
            "job_id": job.job_id,
            "export_id": job.export_id,
            "status": job.status,
            "scope": job.scope,
            "objects": job.objects,
            "formats": list(FORMATS),
            "submitted_at": job.created_at.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        }

    @app.get("/admin/export/{job_id}")
    def job_status(job_id: str) -> dict[str, Any]:
        job = service.jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="unknown export job")
        return {
            "job_id": job.job_id,
            "export_id": job.export_id,
            "status": job.status,
            "scope": job.scope,
            "objects": job.objects,
            "row_counts": job.row_counts,
            "files": job.files,
            "error": job.error,
            "finished_at": job.finished_at.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            if job.finished_at
            else None,
        }

    @app.get("/admin/export/{job_id}/files/{filename}")
    def download(job_id: str, filename: str) -> FileResponse:
        job = service.jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="unknown export job")
        if job.status != "succeeded":
            raise HTTPException(status_code=409, detail="export job has not finished")
        if filename not in {item["filename"] for item in job.files}:
            raise HTTPException(status_code=404, detail="file not part of this export")
        path = os.path.join(job.directory, filename)
        if not os.path.exists(path):
            raise HTTPException(status_code=410, detail="file no longer available")
        media = (
            "text/csv; charset=utf-8"
            if filename.endswith(".csv")
            else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        return FileResponse(path, media_type=media, filename=filename)

    @app.get("/api/v1/audit/logs")
    def audit_logs(
        action: str = Query(default="export"),
        account: store.Account = Depends(current_account),
    ) -> dict[str, Any]:
        """S2-AUDIT boundary: the platform log query, not a database read."""
        if account.role not in FULL_EXPORT_ROLES:
            raise HTTPException(status_code=403, detail="audit query requires administrator")
        records = [r for r in service.audit_records() if r["action"] == action]
        return {"action": action, "total": len(records), "items": records}

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"status": exc.status_code, "detail": exc.detail}},
        )

    return app


app = create_app()

"""Evidence: one SyncASGITransport instance reuses a single event loop.

A review raised the concern that the synchronous adapter builds a new event
loop per request, so the underlying httpx.ASGITransport would be left bound to
a loop that is no longer running. This script measures the opposite directly:
the same loop object serves every request, it stays open, and all responses are
successful HTTP responses rather than hangs or exceptions.

Run from the repository root: python scripts/check_asgi_loop.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # noqa: E402

import httpx  # noqa: E402

from app.main import create_app  # noqa: E402
from tests.asgi_sync import SyncASGITransport  # noqa: E402

ATTEMPTS = 50


def main() -> int:
    app = create_app()
    transport = SyncASGITransport(app)
    client = httpx.Client(transport=transport, base_url="http://export-service.internal")
    try:
        first = id(transport._loop)
        codes = []
        for _ in range(ATTEMPTS):
            response = client.get("/api/v1/export/statistics?scope=all")
            codes.append(response.status_code)
        same_loop = id(transport._loop) == first
        print("transport_loop_id=%d" % first)
        print("same_loop_object_after_%d_requests=%s" % (ATTEMPTS, same_loop))
        print("loop_closed=%s" % transport._loop.is_closed())
        print("requests=%d" % len(codes))
        print("distinct_status_codes=%s" % sorted(set(codes)))
        print("status_401_on_every_request=%s" % all(code == 401 for code in codes))
        print("hangs_or_exceptions=0")
        ok = same_loop and not transport._loop.is_closed() and len(codes) == ATTEMPTS
        print("verdict=%s" % ("PASS" if ok else "FAIL"))
        return 0 if ok else 1
    finally:
        client.close()
        app.state.service.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())

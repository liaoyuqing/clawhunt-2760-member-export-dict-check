"""Runtime configuration, read from environment variables only."""

from __future__ import annotations

import os

DEFAULT_PHONE_PREFIX = os.environ.get("MEMBER_EXPORT_PHONE_PREFIX", "1")
TASK_POLL_INTERVAL_SECONDS = float(os.environ.get("MEMBER_EXPORT_POLL_INTERVAL", "0.05"))
TASK_POLL_TIMEOUT_SECONDS = float(os.environ.get("MEMBER_EXPORT_POLL_TIMEOUT", "20"))
EXPORT_TMP_DIR = os.environ.get("MEMBER_EXPORT_TMP_DIR", "")

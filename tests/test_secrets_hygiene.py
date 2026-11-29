"""Hygiene: no credentials in the tree, and every setting comes from the environment.

Two claims this file makes checkable instead of merely asserted in prose:

1. The repository carries no secret material. What the tests send as a bearer
   value is an *account identifier* for the IAM stub ("who am I"), not a secret
   ("prove it"). A guard test scans every tracked file, so a token pasted into
   the tree later fails the build rather than shipping.
2. Runtime configuration is read from environment variables only - app/config.py
   contains no literal defaults that could be mistaken for deployed settings.
"""

from __future__ import annotations

import pathlib
import re

import pytest

from app import config, store

pytestmark = pytest.mark.hygiene

ROOT = pathlib.Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache"}

SECRET_PATTERNS = [
    ("platform token", re.compile(r"cph_[0-9a-f]{8,}")),
    ("github token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("aws key id", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("slack token", re.compile(r"xox[abpr]-[A-Za-z0-9-]{10,}")),
    ("assigned password", re.compile(r"(?i)\bpassword\s*[=:]\s*[\x22\x27]?[^\s\x22\x27]{4,}")),
    ("assigned secret", re.compile(r"(?i)\bsecret\s*[=:]\s*[\x22\x27]?[^\s\x22\x27]{6,}")),
]


def tracked_files() -> list[pathlib.Path]:
    out = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix in {".pyc", ".pyo"}:
            continue
        out.append(path)
    return sorted(out)


def test_repository_carries_no_secret_literals():
    hits = []
    for path in tracked_files():
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:  # pragma: no cover - unreadable file
            continue
        for label, pattern in SECRET_PATTERNS:
            for match in pattern.finditer(text):
                hits.append("%s:%s:%s" % (path.name, label, match.group(0)[:12]))
    assert hits == [], hits


def test_conftest_credentials_are_account_identifiers_not_secrets():
    """The bearer values are stub identities, and the stub itself is the only key."""
    source = (ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    identifiers = re.findall(r'\w+ = "([a-z]+\.?[a-z]*@member-space\.test)"', source)
    assert sorted(identifiers) == [
        "admin@member-space.test",
        "manager@member-space.test",
        "viewer@member-space.test",
    ]
    assert set(store.ACCOUNTS) == set(identifiers)
    for account in store.ACCOUNTS.values():
        assert "@member-space.test" in account.username


def test_settings_come_from_the_environment_only():
    source = (ROOT / "app" / "config.py").read_text(encoding="utf-8")
    assignments = [
        line for line in source.splitlines()
        if line and not line.startswith(("#", '"', "from", "import", "def", ")", "]", "}"))
    ]
    assert assignments, "config module should define settings"
    for line in assignments:
        assert "os.environ.get(" in line, line
        assert "=" in line and ":" not in line.split("=", 1)[0], line


def test_environment_overrides_are_honoured(monkeypatch):
    """One setting is read at import time; prove the variable is what decides it."""
    monkeypatch.setenv("MEMBER_EXPORT_PHONE_PREFIX", "9")
    reloaded = __import__("importlib").reload(config)
    try:
        assert reloaded.DEFAULT_PHONE_PREFIX == "9"
    finally:
        monkeypatch.delenv("MEMBER_EXPORT_PHONE_PREFIX", raising=False)
        __import__("importlib").reload(config)

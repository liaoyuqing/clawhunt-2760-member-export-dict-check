"""Data-dictionary conformance: bidirectional header comparison (AC2).

Only a bidirectional diff is honest. Reporting missing columns alone hides the
opposite and more dangerous failure: the export shipping a field the dictionary
does not sanction (typically an internal column such as a raw phone or a
soft-delete marker). Set equality alone hides a third one: same fields, wrong
order, which breaks any downstream reader that addresses columns by position.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class HeaderDiff:
    object_name: str
    fmt: str
    expected: list[str]
    actual: list[str]
    missing: list[str] = field(default_factory=list)
    extra: list[str] = field(default_factory=list)
    order_mismatch: list[str] = field(default_factory=list)
    duplicate_columns: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not (
            self.missing
            or self.extra
            or self.order_mismatch
            or self.duplicate_columns
        )

    def summary(self) -> str:
        """Human-readable diff naming every offending field."""
        lines = [
            "%s.%s header vs dictionary v1.0" % (self.object_name, self.fmt),
            "  expected (%d): %s" % (len(self.expected), ", ".join(self.expected)),
            "  actual   (%d): %s" % (len(self.actual), ", ".join(self.actual)),
            "  missing (%d): %s" % (len(self.missing), ", ".join(self.missing) or "-"),
            "  extra   (%d): %s" % (len(self.extra), ", ".join(self.extra) or "-"),
            "  order_mismatch (%d): %s"
            % (len(self.order_mismatch), ", ".join(self.order_mismatch) or "-"),
            "  duplicate_columns (%d): %s"
            % (len(self.duplicate_columns), ", ".join(self.duplicate_columns) or "-"),
        ]
        return chr(10).join(lines)

    def verdict(self) -> str:
        return "PASS" if self.ok else "FAIL"


def compare_headers(
    object_name: str, fmt: str, expected: list[str], actual: list[str]
) -> HeaderDiff:
    """Diff a file header against the dictionary field list."""
    missing = [name for name in expected if name not in actual]
    extra = [name for name in actual if name not in expected]
    shared_actual = [name for name in actual if name in expected]
    shared_expected = [name for name in expected if name in actual]
    order_mismatch: list[str] = []
    if not missing and not extra and shared_actual != shared_expected:
        # Same field set, different sequence: report the first divergent index
        # plus every field whose position moved.
        for idx, (want, got) in enumerate(zip(shared_expected, shared_actual)):
            if want != got:
                order_mismatch.append(
                    "position %d: dictionary=%s file=%s" % (idx, want, got)
                )
    duplicates = sorted({name for name in actual if actual.count(name) > 1})
    return HeaderDiff(
        object_name=object_name,
        fmt=fmt,
        expected=list(expected),
        actual=list(actual),
        missing=missing,
        extra=extra,
        order_mismatch=order_mismatch,
        duplicate_columns=duplicates,
    )


def load_dictionary(path: Path) -> dict[str, list[str]]:
    """Load fixtures/data_dictionary_v1.json into {object: [field, ...]}."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    if "objects" not in payload:
        raise ValueError("dictionary is missing the objects mapping")
    return {name: list(spec["fields"]) for name, spec in payload["objects"].items()}


def dictionary_meta(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {key: payload[key] for key in payload if key != "objects"}

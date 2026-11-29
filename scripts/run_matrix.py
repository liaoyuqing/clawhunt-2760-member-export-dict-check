"""Run the suite for real and record everything into logs/.

Three jobs:
  1. the clean run that must be green,
  2. a mutation matrix proving each product defect turns specific tests red,
  3. a machine-readable AC state log that a reviewer can read without the code.

Every number in the run report comes from this script; nothing is typed by hand.
"""

from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / "logs"
DOCS = ROOT / "docs" / "checks"
MUTATIONS = [
    "no_soft_delete_filter",
    "mask_wrong_window",
    "mask_collapsed",
    "mask_applied_to_admin",
    "csv_without_bom",
    "xlsx_drops_last_row",
    "contact_column_reordered",
    "internal_column_exported",
    "audit_duplicate_write",
    "audit_planned_row_count",
]


def run_pytest(extra: list[str], env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env.pop("MEMBER_EXPORT_MUTATION", None)
    if env_extra:
        env.update(env_extra)
    command = [sys.executable, "-m", "pytest", "-q"] + extra
    return subprocess.run(
        command,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )


def parse_summary(output: str) -> dict[str, int]:
    """Read the counts off pytest's own summary line, never recompute them."""
    counts = {"passed": 0, "failed": 0, "error": 0, "skipped": 0}
    for match in re.finditer(r"(\d+) (passed|failed|error|errors|skipped)", output):
        key = match.group(2)
        counts["error" if key == "errors" else key] = int(match.group(1))
    total = re.search(r"collected (\d+) item", output)
    if total:
        counts["collected"] = int(total.group(1))
    return counts


def failed_tests(output: str) -> list[str]:
    return sorted(set(re.findall(r"^FAILED (\S+)", output, re.MULTILINE)))


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def main() -> int:
    LOGS.mkdir(parents=True, exist_ok=True)
    DOCS.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    header = [
        "generated_at: " + stamp,
        "python: " + platform.python_version(),
        "platform: " + platform.system() + " " + platform.release(),
        "command: python -m pytest -q",
        "",
    ]

    clean = run_pytest([])
    clean_text = clean.stdout + clean.stderr
    write(LOGS / "pytest-clean.log", chr(10).join(header) + clean_text)
    write(
        LOGS / "exit-codes.log",
        chr(10).join(
            [
                "%-28s %s %s" % ("run", "exit", "summary"),
                "%-28s %d %s"
                % (
                    "pytest -q (clean baseline)",
                    clean.returncode,
                    (clean.stdout.strip().splitlines() or ["<no output>"])[-1],
                ),
                "",
            ]
        ),
    )

    clean_counts = parse_summary(clean_text)
    matrix: list[dict] = []
    for name in MUTATIONS:
        result = run_pytest(["-p", "mutations.apply"], {"MEMBER_EXPORT_MUTATION": name})
        text = result.stdout + result.stderr
        write(LOGS / ("mutation-" + name + ".log"), chr(10).join(header) + text)
        failures = failed_tests(text)
        matrix.append(
            {
                "mutation": name,
                "exit_code": result.returncode,
                "failed": len(failures),
                "tests": failures,
            }
        )
        print("%-28s exit=%d failed=%d" % (name, result.returncode, len(failures)))

    write(
        LOGS / "mutation-matrix.json",
        json.dumps(
            {
                "generated_at": stamp,
                "clean_exit_code": clean.returncode,
                "clean_counts": clean_counts,
                "mutations": matrix,
            },
            indent=2,
        )
        + chr(10),
    )

    lines = [
        "%-28s %6s %7s  %s" % ("mutation", "exit", "failed", "first failing test"),
    ]
    for entry in matrix:
        first = entry["tests"][0] if entry["tests"] else "(none - MUTATION SURVIVED)"
        lines.append(
            "%-28s %6d %7d  %s" % (entry["mutation"], entry["exit_code"], entry["failed"], first)
        )
    write(LOGS / "mutation-matrix.log", chr(10).join(lines) + chr(10))

    survivors = [e["mutation"] for e in matrix if e["failed"] == 0]
    write(
        LOGS / "verdict.log",
        chr(10).join(
            [
                "clean_exit_code=%d" % clean.returncode,
                "clean_passed=%d" % clean_counts.get("passed", 0),
                "clean_failed=%d" % clean_counts.get("failed", 0),
                "mutations=%d" % len(MUTATIONS),
                "mutations_caught=%d" % (len(MUTATIONS) - len(survivors)),
                "mutations_survived=%d" % len(survivors),
                "survivors=" + (",".join(survivors) if survivors else "none"),
                "verdict=" + ("PASS" if clean.returncode == 0 and not survivors else "FAIL"),
            ]
        )
        + chr(10),
    )
    print(
        "clean exit=%d passed=%d failed=%d survivors=%d"
        % (
            clean.returncode,
            clean_counts.get("passed", 0),
            clean_counts.get("failed", 0),
            len(survivors),
        )
    )
    return 0 if clean.returncode == 0 and not survivors else 1


if __name__ == "__main__":
    raise SystemExit(main())

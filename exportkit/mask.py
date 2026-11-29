"""Role-driven phone masking checks (AC3).

A "contains an asterisk" assertion is too weak: it also passes when the whole
value collapsed to a fixed star string, or when the wrong four digits were
hidden. The window itself is NOT hardcoded here - it is read from the data
dictionary (fixtures/data_dictionary_v1.json), which is the single source of
truth for the field list, the masked positions and the mask character. If the
dictionary moves the window, these checks move with it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class MaskSpec:
    """The masking contract as declared by the data dictionary (1-based positions)."""

    positions: tuple[int, ...]
    char: str

    @property
    def start(self) -> int:
        return min(self.positions) - 1

    @property
    def stop(self) -> int:
        return max(self.positions)

    @property
    def masked_value(self) -> str:
        return self.char * len(self.positions)


def load_mask_spec(dictionary_path: Path) -> MaskSpec:
    """Read contact.masking from the dictionary: positions + character."""
    payload = json.loads(dictionary_path.read_text(encoding="utf-8"))
    spec = payload["objects"]["contact"]["masking"]
    positions = tuple(int(position) for position in spec["mask_positions"])
    if not positions:
        raise ValueError("dictionary declares an empty mask_positions list")
    return MaskSpec(positions=positions, char=str(spec["mask_char"]))


@dataclass
class MaskCheck:
    total: int = 0
    masked_ok: int = 0
    failures: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.total > 0 and not self.failures


def check_masked(phone: str, original: str, spec: MaskSpec) -> list[str]:
    """Return the list of ways one masked value breaks the masking contract."""
    problems: list[str] = []
    if len(phone) != len(original):
        problems.append(
            "length %d != %d (truncated or padded)" % (len(phone), len(original))
        )
        return problems
    if phone[spec.start:spec.stop] != spec.masked_value:
        problems.append(
            "positions %d..%d are %r, expected %r"
            % (spec.start + 1, spec.stop, phone[spec.start:spec.stop], spec.masked_value)
        )
    if phone[:spec.start] != original[:spec.start]:
        problems.append(
            "leading digits altered: %r vs %r" % (phone[:spec.start], original[:spec.start])
        )
    if phone[spec.stop:] != original[spec.stop:]:
        problems.append(
            "trailing digits altered: %r vs %r" % (phone[spec.stop:], original[spec.stop:])
        )
    if phone.count(spec.char) != len(spec.positions):
        problems.append(
            "masked segment carries %d %r, expected %d"
            % (phone.count(spec.char), spec.char, len(spec.positions)),
        )
    return problems


def audit_masking(pairs: list[tuple[str, str]], spec: MaskSpec) -> MaskCheck:
    """pairs: (exported phone, original phone) for every exported contact."""
    result = MaskCheck(total=len(pairs))
    for exported, original in pairs:
        problems = check_masked(exported, original, spec)
        if problems:
            result.failures.append("%s <- %s: %s" % (exported, original, "; ".join(problems)))
        else:
            result.masked_ok += 1
    return result


def masking_is_absent(pairs: list[tuple[str, str]]) -> list[str]:
    """Every exported value must equal the stored value when no masking applies."""
    return [
        "%s != %s" % (exported, original)
        for exported, original in pairs
        if exported != original
    ]

"""Role-driven phone masking checks (AC3).

A "contains an asterisk" assertion is too weak: it also passes when the whole
value collapsed to a fixed star string, or when the wrong four digits were
hidden. The check below pins the exact window.
"""

from __future__ import annotations

from dataclasses import dataclass, field

MASK = "****"
MASK_START = 3
MASK_END = 7


@dataclass
class MaskCheck:
    total: int = 0
    masked_ok: int = 0
    failures: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.total > 0 and not self.failures


def check_masked(phone: str, original: str) -> list[str]:
    """Return the list of ways one masked value breaks the masking contract."""
    problems: list[str] = []
    if len(phone) != 11:
        problems.append("length %d != 11 (truncated or padded)" % len(phone))
        return problems
    if phone[MASK_START:MASK_END] != MASK:
        problems.append(
            "positions %d..%d are %r, expected %r"
            % (MASK_START + 1, MASK_END, phone[MASK_START:MASK_END], MASK)
        )
    if phone[:MASK_START] != original[:MASK_START]:
        problems.append("leading digits altered: %r vs %r" % (phone[:MASK_START], original[:MASK_START]))
    if phone[MASK_END:] != original[MASK_END:]:
        problems.append(
            "trailing digits altered: %r vs %r" % (phone[MASK_END:], original[MASK_END:])
        )
    if phone.count("*") != 4:
        problems.append("masked segment carries %d asterisks, expected 4" % phone.count("*"))
    return problems


def audit_masking(pairs: list[tuple[str, str]]) -> MaskCheck:
    """pairs: (exported phone, original phone) for every exported contact."""
    result = MaskCheck(total=len(pairs))
    for exported, original in pairs:
        problems = check_masked(exported, original)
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

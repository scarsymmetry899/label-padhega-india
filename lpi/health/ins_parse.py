"""Match INS and E numbers written the way Indian labels actually print them."""

from __future__ import annotations

import re

from lpi.health.ins_index import known_codes

_ROMAN = {"i": "(i)", "ii": "(ii)", "iii": "(iii)", "iv": "(iv)", "v": "(v)", "vi": "(vi)"}
# INS 211, E211, E-211, INS-211(i), INS 150d, INS 500(ii)
_EXPLICIT = re.compile(
    r"(?<![A-Za-z0-9])(?:INS|E)[\s\-]*(\d{3,4})\s*(?:(\([ivx]+\))|([a-z]{1,3}))?(?![A-Za-z0-9])",
    re.IGNORECASE,
)
# A bare code such as "(211)" or "150d", rejected when it is really "100 g".
_BARE = re.compile(
    r"(?<![\d.])(\d{3,4})\s*(?:(\([ivx]+\))|([a-z]))?(?![\d])(?!\s*(?:kcal|kj|mcg|µg|ug|mg|kg|ml|mm|cm|g|l|%|rs)\b)",
    re.IGNORECASE,
)
_UNIT_SUFFIX = {"g", "l"}


def canonical_ins(number: str, suffix: str = "") -> str:
    """Build ``INS 211``, ``INS 150d`` or ``INS 500(ii)`` from pieces."""
    extra = suffix.strip().lower()
    if extra in _ROMAN:
        extra = _ROMAN[extra]
    elif extra in {f"({key})" for key in _ROMAN}:
        extra = extra
    elif len(extra) > 1 and extra.isalpha() and extra in _ROMAN:
        extra = _ROMAN[extra]
    return f"INS {number}{extra}"


def _suffix_from(paren: str | None, letters: str | None) -> str:
    raw = (paren or letters or "").lower()
    if not raw:
        return ""
    if raw in _UNIT_SUFFIX:
        return raw
    return canonical_ins("0", raw)[len("INS 0") :]


def codes_in_text(text: str | None) -> list[str]:
    """Return canonical INS codes found in ingredient text, in reading order."""
    spans = code_spans(text or "")
    found: list[str] = []
    seen: set[str] = set()
    for _start, _end, code in spans:
        if code not in seen:
            seen.add(code)
            found.append(code)
    return found


def code_spans(text: str) -> list[tuple[int, int, str]]:
    """Return ``(start, end, canonical code)`` spans, explicit codes first."""
    if not text:
        return []
    occupied: list[tuple[int, int]] = []
    found: list[tuple[int, int, str]] = []
    known = known_codes()

    for match in _EXPLICIT.finditer(text):
        suffix = _suffix_from(match.group(2), match.group(3))
        if suffix in _UNIT_SUFFIX:
            continue
        code = canonical_ins(match.group(1), suffix)
        found.append((match.start(), match.end(), code))
        occupied.append((match.start(), match.end()))

    for match in _BARE.finditer(text):
        if _overlaps(match.start(), match.end(), occupied):
            continue
        letters = (match.group(3) or "").lower()
        if letters in _UNIT_SUFFIX:
            continue
        suffix = _suffix_from(match.group(2), match.group(3))
        code = canonical_ins(match.group(1), suffix)
        base = f"INS {match.group(1)}"
        if suffix:
            if code not in known:
                continue
        elif base not in known and code not in known:
            continue
        found.append((match.start(), match.end(), code))
        occupied.append((match.start(), match.end()))

    found.sort(key=lambda item: (item[0], -(item[1] - item[0])))
    return found


def _overlaps(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(start < stop and end > begin for begin, stop in spans)

"""Find red and amber ingredient spans and wrap them for tap-to-explain."""

from __future__ import annotations

import re
from dataclasses import dataclass
from html import escape
from urllib.parse import quote

from markupsafe import Markup

from lpi.health.aliases import HIDDEN_ALIASES, IngredientAlias
from lpi.health.ins_index import load_index
from lpi.health.ins_parse import code_spans


@dataclass(frozen=True)
class FlagSpan:
    """One highlighted ingredient or INS code."""

    start: int
    end: int
    tier: str
    slug: str
    label: str
    blurb: str


def _slug_for_code(code: str) -> str:
    token = code.lower().replace(" ", "-").replace("(", "").replace(")", "")
    return token


def _tier_for_code(code: str) -> tuple[str, str, str]:
    """Risk, label and blurb. Curated registry wins over the taxonomy default."""
    from lpi.health.additives import decode_additive

    decoded = decode_additive(code)
    tier = decoded.risk_tier.value
    if tier not in ("red", "amber", "green"):
        tier = "amber"
    blurb = decoded.plain_english
    if decoded.kid_note:
        blurb = f"{blurb} {decoded.kid_note}"
    return tier, f"{decoded.code} {decoded.name}", blurb


def _synonym_pattern() -> tuple[re.Pattern[str], dict[str, str]]:
    parts: list[tuple[int, str, str]] = []
    for record in load_index().values():
        code = str(record["code"])
        for name in record.get("synonyms") or []:
            cleaned = " ".join(str(name).split())
            if len(cleaned) < 8:
                continue
            parts.append((len(cleaned), cleaned, code))
    parts.sort(key=lambda item: -item[0])
    # Cap the alternation so a long label stays cheap to scan.
    chosen = parts[:800]
    codes = {name.lower(): code for _length, name, code in chosen}
    if not chosen:
        return re.compile(r"(?!)"), codes
    body = "|".join(re.escape(name) for _length, name, _code in chosen)
    pattern = re.compile(rf"(?<![A-Za-z])(?:{body})(?![A-Za-z])", re.IGNORECASE)
    return pattern, codes


_SYNONYM_RE: re.Pattern[str] | None = None
_SYNONYM_CODES: dict[str, str] = {}


def _synonyms() -> re.Pattern[str]:
    global _SYNONYM_RE, _SYNONYM_CODES
    if _SYNONYM_RE is None:
        _SYNONYM_RE, _SYNONYM_CODES = _synonym_pattern()
    return _SYNONYM_RE


def _alias_patterns() -> list[tuple[re.Pattern[str], IngredientAlias]]:
    compiled: list[tuple[re.Pattern[str], IngredientAlias]] = []
    ordered = sorted(HIDDEN_ALIASES, key=lambda alias: -max(len(p) for p in alias.patterns))
    for alias in ordered:
        body = "|".join(re.escape(name) for name in sorted(alias.patterns, key=len, reverse=True))
        compiled.append((re.compile(rf"(?<![A-Za-z])(?:{body})(?![A-Za-z])", re.IGNORECASE), alias))
    return compiled


_ALIAS_RES = _alias_patterns()


def find_flags(text: str | None) -> list[FlagSpan]:
    """Return non-overlapping red/amber spans. Green additives are left as plain text."""
    if not text:
        return []
    raw: list[FlagSpan] = []
    for start, end, code in code_spans(text):
        tier, label, blurb = _tier_for_code(code)
        if tier == "green":
            continue
        raw.append(FlagSpan(start, end, tier, _slug_for_code(code), label, blurb[:280]))
    synonym_re = _synonyms()
    code_by_name = _SYNONYM_CODES
    for match in synonym_re.finditer(text):
        code = code_by_name.get(match.group(0).lower())
        if not code:
            continue
        tier, label, blurb = _tier_for_code(code)
        if tier == "green":
            continue
        raw.append(
            FlagSpan(match.start(), match.end(), tier, _slug_for_code(code), label, blurb[:280])
        )
    for pattern, alias in _ALIAS_RES:
        tier = alias.tier
        label = alias.label
        blurb = alias.blurb
        slug = alias.slug
        if alias.slug.startswith("ins-"):
            code = "INS " + alias.slug.removeprefix("ins-")
            tier, label, blurb = _tier_for_code(code)
            if tier == "green":
                tier = alias.tier
        for match in pattern.finditer(text):
            raw.append(FlagSpan(match.start(), match.end(), tier, slug, label, blurb[:280]))
    return _resolve(raw)


def _resolve(spans: list[FlagSpan]) -> list[FlagSpan]:
    ordered = sorted(spans, key=lambda span: (span.start, -(span.end - span.start)))
    kept: list[FlagSpan] = []
    cursor = -1
    for span in ordered:
        if span.start < cursor:
            continue
        kept.append(span)
        cursor = span.end
    return kept


def highlight_ingredients(text: str | None) -> Markup:
    """Escape ingredient text and wrap red/amber flags in links to their cards."""
    if not text:
        return Markup("")
    pieces: list[str] = []
    last = 0
    for span in find_flags(text):
        pieces.append(escape(text[last : span.start]))
        href = f"/additives?q={quote(span.label)}#{escape(span.slug)}"
        pieces.append(
            f'<a class="flag-link flag-{span.tier}" href="{href}" '
            f'data-slug="{escape(span.slug)}" data-title="{escape(span.label)}" '
            f'data-blurb="{escape(span.blurb)}">{escape(text[span.start : span.end])}</a>'
        )
        last = span.end
    pieces.append(escape(text[last:]))
    return Markup("".join(pieces))

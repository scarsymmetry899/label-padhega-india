"""Build the compact INS index from the Open Food Facts additives taxonomy.

Source (ODbL, names and classes traced to Codex CXG 36-1989 via OFF):
https://raw.githubusercontent.com/openfoodfacts/openfoodfacts-server/main/taxonomies/additives.txt

The script keeps facts that are in the taxonomy (name, class, synonyms, EFSA
opinion fields). It does not invent health claims. Run from the repo root:

    uv run python scripts/build_ins_index.py /path/to/additives.txt
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROMAN = {"i": "(i)", "ii": "(ii)", "iii": "(iii)", "iv": "(iv)", "v": "(v)", "vi": "(vi)"}
_E_NUMBER = re.compile(r"(\d{3,4})(?:\(([a-z]{1,4}|[ivx]+)\)|([a-z]{1,4}|[ivx]+))?", re.I)
_CAS = re.compile(r"^\d{2,7}-\d{2}-\d$", re.I)
_STOP = {
    "acid",
    "colour",
    "color",
    "salt",
    "sugar",
    "oil",
    "fat",
    "natural",
    "artificial",
    "flavour",
    "flavor",
    "vitamin",
    "starch",
    "gum",
    "powder",
    "extract",
    "agent",
    "food",
    "additive",
}


def canonical(raw: str) -> str:
    """Turn an OFF e-number token into ``INS 211`` / ``INS 150d`` / ``INS 500(ii)``."""
    match = _E_NUMBER.search(raw.strip().lower().replace(" ", ""))
    if match is None:
        return ""
    num, paren, suffix = match.group(1), match.group(2), match.group(3)
    extra = (paren or suffix or "").lower()
    if not extra:
        return f"INS {num}"
    if extra in ROMAN:
        return f"INS {num}{ROMAN[extra]}"
    if extra.isalpha() and len(extra) == 1:
        return f"INS {num}{extra}"
    return ""


def _field(line: str, key: str) -> str | None:
    prefix = f"{key}:en:"
    if line.startswith(prefix):
        return line[len(prefix) :].strip()
    return None


def _synonyms(en_value: str, code: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for part in en_value.split(","):
        name = " ".join(part.strip().split())
        if not name or _CAS.match(name):
            continue
        if canonical(name) == code or name.lower().replace(" ", "") in {
            code.lower().replace(" ", ""),
            code.lower().replace("ins ", "e"),
        }:
            continue
        if name.lower() in _STOP or len(name) < 6:
            continue
        if any(ch.isdigit() for ch in name) and " " not in name:
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(name)
        if len(out) == 8:
            break
    return out


def _risk(classes: list[str], overexposure: str) -> str:
    if overexposure == "high":
        return "red"
    if overexposure == "moderate":
        return "amber"
    cautious = {"preservative", "colour", "color", "sweetener", "flavour-enhancer", "emulsifier"}
    if set(classes) & cautious:
        return "amber"
    return "green"


def _children_over(text: str) -> bool:
    lowered = text.lower()
    return any(token in lowered for token in ("children", "toddlers", "infants"))


def parse_taxonomy(text: str) -> dict[str, dict[str, object]]:
    """Parse OFF taxonomy blocks into one record per canonical INS code."""
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            if current:
                blocks.append(current)
                current = []
            continue
        if stripped.startswith("#"):
            continue
        current.append(stripped)
    if current:
        blocks.append(current)

    chosen: dict[str, dict[str, object]] = {}
    for block in blocks:
        en_value = ""
        data: dict[str, str] = {}
        for line in block:
            if line.startswith("en: ") and not en_value:
                en_value = line[4:].strip()
            for key in (
                "e_number",
                "additives_classes",
                "efsa_evaluation",
                "efsa_evaluation_adi",
                "efsa_evaluation_date",
                "efsa_evaluation_url",
                "efsa_evaluation_overexposure_risk",
                "efsa_evaluation_exposure_mean_greater_than_adi",
                "efsa_evaluation_exposure_95th_greater_than_adi",
                "wikipedia",
            ):
                value = _field(line, key)
                if value and key not in data:
                    data[key] = value
        code = canonical(data.get("e_number", ""))
        if not code or not en_value:
            continue
        classes = [
            part.split(":")[-1].strip().lower().replace(" ", "-")
            for part in data.get("additives_classes", "").split(",")
            if part.strip()
        ]
        names = _synonyms(en_value, code)
        display = names[0] if names else code
        over = data.get("efsa_evaluation_overexposure_risk", "")
        over = over.split(":")[-1].strip().lower()
        exposure = " ".join(
            (
                data.get("efsa_evaluation_exposure_mean_greater_than_adi", ""),
                data.get("efsa_evaluation_exposure_95th_greater_than_adi", ""),
            )
        )
        record: dict[str, object] = {
            "code": code,
            "name": display,
            "classes": classes,
            "synonyms": names[:8],
            "fallback_risk": _risk(classes, over),
            "children_over_adi": _children_over(exposure),
        }
        if data.get("efsa_evaluation_url"):
            record["efsa"] = {
                "title": data.get("efsa_evaluation", "")[:240],
                "adi": data.get("efsa_evaluation_adi", ""),
                "date": data.get("efsa_evaluation_date", ""),
                "url": data["efsa_evaluation_url"],
                "overexposure": over,
            }
        wiki = data.get("wikipedia", "")
        if wiki.startswith("http"):
            record["wikipedia"] = wiki
        previous = chosen.get(code)
        if previous is None or _richness(record) > _richness(previous):
            chosen[code] = record
    return dict(sorted(chosen.items(), key=lambda item: item[0]))


def _richness(record: dict[str, object]) -> int:
    score = len(record.get("classes") or []) * 3
    score += 5 if record.get("efsa") else 0
    score += min(len(record.get("synonyms") or []), 4)
    return score


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: build_ins_index.py additives.txt")
    payload = parse_taxonomy(Path(sys.argv[1]).read_text(encoding="utf-8"))
    out = {
        "_meta": {
            "source": (
                "Open Food Facts additives taxonomy "
                "(openfoodfacts-server taxonomies/additives.txt), "
                "ODbL. Names and functional classes follow Codex Alimentarius CXG 36-1989. "
                "EFSA fields are copied from that taxonomy when present."
            ),
            "count": len(payload),
        },
        "additives": payload,
    }
    dest = Path("lpi/health/data/ins_index.json")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {len(payload)} additives to {dest}")


if __name__ == "__main__":
    main()

"""Codex INS names and classes sourced from the Open Food Facts additives taxonomy.

The JSON is built by ``scripts/build_ins_index.py``. Entries are names, functional
classes, synonyms, and EFSA fields copied from that taxonomy. They are not
hand-written health claims.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from lpi.schemas.health import DecodedAdditive, TrafficLight

_PATH = Path(__file__).resolve().parent / "data" / "ins_index.json"

_CLASS_LABEL = {
    "preservative": "Preservative",
    "colour": "Colour",
    "color": "Colour",
    "sweetener": "Sweetener",
    "flavour-enhancer": "Flavour enhancer",
    "emulsifier": "Emulsifier",
    "humectant": "Humectant",
    "stabiliser": "Stabiliser",
    "stabilizer": "Stabiliser",
    "thickener": "Thickener",
    "antioxidant": "Antioxidant",
    "acid": "Acid",
    "acidity-regulator": "Acidity regulator",
    "raising-agent": "Raising agent",
    "sequestrant": "Sequestrant",
    "glazing-agent": "Glazing agent",
    "flavouring": "Flavouring",
    "carrier": "Carrier",
    "bulking-agent": "Bulking agent",
}


@lru_cache(maxsize=1)
def load_index() -> dict[str, dict[str, Any]]:
    """Return the INS code → taxonomy record map. ``_meta`` is not included."""
    raw = json.loads(_PATH.read_text(encoding="utf-8"))
    additives = raw.get("additives", {})
    if not isinstance(additives, dict):
        return {}
    return {str(code): dict(record) for code, record in additives.items()}


def index_meta() -> dict[str, Any]:
    """Provenance note stored beside the additive records."""
    raw = json.loads(_PATH.read_text(encoding="utf-8"))
    meta = raw.get("_meta", {})
    return dict(meta) if isinstance(meta, dict) else {}


def known_codes() -> set[str]:
    """Canonical codes present in the sourced index."""
    return set(load_index())


def class_label(classes: list[str]) -> str:
    """Join Codex functional classes into a short English label."""
    labels = [_CLASS_LABEL.get(name, name.replace("-", " ").title()) for name in classes if name]
    return ", ".join(labels) if labels else "Food additive"


def decoded_from_index(code: str) -> DecodedAdditive | None:
    """Fallback decoder for an INS code that is not in the curated registry.

    Risk comes from the taxonomy's EFSA overexposure flag or, when that flag
    is absent, from the functional class. The wording stays at that level.
    """
    record = load_index().get(code)
    if record is None:
        return None
    classes = [str(item) for item in record.get("classes") or []]
    risk_name = str(record.get("fallback_risk") or "amber")
    try:
        risk = TrafficLight(risk_name)
    except ValueError:
        risk = TrafficLight.AMBER
    efsa = record.get("efsa") if isinstance(record.get("efsa"), dict) else None
    if efsa and efsa.get("url"):
        plain = (
            f"{record.get('name')} is listed as a {class_label(classes).lower()}. "
            f"EFSA has a re-evaluation on file"
            + (f" (ADI {efsa.get('adi')} mg/kg bw/day)" if efsa.get("adi") else "")
            + ". See the ingredients card for the opinion link."
        )
    else:
        plain = (
            f"{record.get('name')} is listed in Codex CXG 36-1989 as a "
            f"{class_label(classes).lower()}. No additive-specific EFSA flag is stored here."
        )
    sweetener = "sweetener" in classes
    polyol = sweetener and any(
        token in str(record.get("name") or "").lower()
        for token in (
            "maltitol",
            "sorbitol",
            "xylitol",
            "isomalt",
            "mannitol",
            "erythritol",
            "lactitol",
        )
    )
    kid_safe = risk != TrafficLight.RED and not sweetener
    kid_note = None
    if record.get("children_over_adi"):
        kid_note = (
            "EFSA's exposure assessment found that children's intakes can exceed the ADI. "
            "That is a population figure, not a prediction for one child."
        )
        kid_safe = False
    elif polyol:
        kid_note = (
            "Polyols such as maltitol and sorbitol can cause bloating or a laxative effect "
            "in large amounts (EFSA). They are not infant foods."
        )
    elif sweetener:
        kid_note = (
            "A non-sugar sweetener. WHO (2023) advises against using non-sugar sweeteners "
            "for weight control. FSSAI infant-food standards generally do not allow them."
        )
    return DecodedAdditive(
        code=code,
        name=str(record.get("name") or code),
        ins_class=class_label(classes),
        risk_tier=risk,
        kid_safe=kid_safe,
        plain_english=plain,
        kid_note=kid_note,
        source_citation="Codex CXG 36-1989 / Open Food Facts additives taxonomy / EFSA when linked",
    )

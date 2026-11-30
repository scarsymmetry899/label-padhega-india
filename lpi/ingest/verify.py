"""Cross-checking and human verification routing for real-label ground truth."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

from lpi.ingest.ocr import extract_text_from_image, parse_nutrition_from_ocr_text
from lpi.schemas.common import VerifierType
from lpi.schemas.real import RealProductRecord


def values_match(expected: Decimal, observed: Decimal) -> bool:
    """Return True if observed is within ±2% or ±0.1 unit of expected."""
    diff = abs(expected - observed)
    tol = max(Decimal("0.1"), abs(expected) * Decimal("0.02"))
    return diff <= tol


def verify_record_with_ocr(
    record: RealProductRecord,
    ocr_reader: Callable[[Path], str] = extract_text_from_image,
    min_matched_fields: int = 2,
) -> tuple[RealProductRecord, bool]:
    """Verify OFF nutriments against OCR text on the nutrition panel image."""
    if not record.local_nutrition_image:
        return record, False
    img_path = Path(record.local_nutrition_image)
    if not img_path.exists():
        return record, False

    text = ocr_reader(img_path)
    ocr_vals = parse_nutrition_from_ocr_text(text)
    if not ocr_vals:
        return record, False

    matched: list[str] = []
    disagreed: list[str] = []
    for field, obs_val in ocr_vals.items():
        nv = record.nutriments_per_100.get(field)
        if nv is None:
            continue
        if values_match(nv.value, obs_val):
            matched.append(field)
        else:
            disagreed.append(field)

    if len(matched) >= min_matched_fields and not disagreed:
        updated_prov = record.provenance.model_copy(
            update={
                "fields_verified": matched,
                "confidence": 0.92 if len(matched) == 2 else 0.96,
                "verifier": VerifierType.OCR_MATCH,
            }
        )
        return record.model_copy(update={"provenance": updated_prov}), True

    if matched:
        ratio = len(matched) / (len(matched) + len(disagreed))
        updated_prov = record.provenance.model_copy(
            update={
                "fields_verified": [],
                "confidence": round(min(0.85, 0.5 + 0.35 * ratio), 2),
                "verifier": VerifierType.SOURCE_STRUCTURED,
            }
        )
        return record.model_copy(update={"provenance": updated_prov}), False

    return record, False


def verify_batch(
    records: list[RealProductRecord],
    verified_path: Path = Path("data/real/verified.jsonl"),
    needs_review_path: Path = Path("data/real/needs_review.jsonl"),
    ocr_reader: Callable[[Path], str] = extract_text_from_image,
) -> tuple[list[RealProductRecord], list[RealProductRecord]]:
    """Partition normalised records into verified.jsonl and needs_review.jsonl."""
    verified: list[RealProductRecord] = []
    needs_review: list[RealProductRecord] = []

    for rec in records:
        updated, ok = verify_record_with_ocr(rec, ocr_reader=ocr_reader)
        if ok and updated.provenance.confidence >= 0.9:
            verified.append(updated)
        else:
            needs_review.append(updated)

    save_jsonl_records(verified, verified_path)
    save_jsonl_records(needs_review, needs_review_path)
    return verified, needs_review


def apply_human_review(
    barcode: str,
    approved: bool,
    fields_verified: list[str] | None = None,
    verified_path: Path = Path("data/real/verified.jsonl"),
    needs_review_path: Path = Path("data/real/needs_review.jsonl"),
) -> RealProductRecord | None:
    """Move a record from needs_review.jsonl to verified.jsonl (if approved) or drop it."""
    pending = load_jsonl_records(needs_review_path)
    target: RealProductRecord | None = None
    remaining: list[RealProductRecord] = []
    for rec in pending:
        if rec.barcode == barcode and target is None:
            target = rec
        else:
            remaining.append(rec)

    if target is None:
        return None

    save_jsonl_records(remaining, needs_review_path)
    if not approved:
        return target

    verified_fields = (
        fields_verified if fields_verified is not None else sorted(target.nutriments_per_100.keys())
    )
    updated_prov = target.provenance.model_copy(
        update={
            "fields_verified": verified_fields,
            "confidence": 1.0,
            "verifier": VerifierType.HUMAN,
        }
    )
    verified_rec = target.model_copy(update={"provenance": updated_prov})

    existing_verified = [r for r in load_jsonl_records(verified_path) if r.barcode != barcode]
    existing_verified.append(verified_rec)
    save_jsonl_records(existing_verified, verified_path)
    return verified_rec


def load_jsonl_records(path: Path) -> list[RealProductRecord]:
    """Load RealProductRecord items from a JSONL file."""
    if not path.exists():
        return []
    out: list[RealProductRecord] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            text = line.strip()
            if text:
                out.append(RealProductRecord.model_validate_json(text))
    return out


def save_jsonl_records(records: list[RealProductRecord], path: Path) -> Path:
    """Write RealProductRecord items deterministically to a JSONL file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(rec.model_dump_json() + "\n")
    return path

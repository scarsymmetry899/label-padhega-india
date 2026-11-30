"""Thin, budget-safe model adapters with strict JSON output parsing."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import yaml
from dotenv import load_dotenv

from lpi.ingest.ocr import extract_text_from_image, parse_nutrition_from_ocr_text
from lpi.schemas.eval import ModelResult
from lpi.schemas.task import Task

MODELS_CONFIG_PATH = Path(__file__).resolve().parent.parent.parent / "configs" / "models.yaml"

SYSTEM_PROMPT = (
    "You are evaluating a visual food label, GST restaurant bill, or specimen prescription. "
    "Answer the question strictly using ONLY what is visible in the image(s). "
    "Return ONLY valid JSON with keys: "
    '{"answer": <number|string|boolean|list>, "unit": <string|null>, "confidence": <0..1>}. '
    'If a required field is covered, illegible, or blurry, set answer to "NOT_VISIBLE". '
    'If the requested field is absent from the label, set answer to "NOT_ON_LABEL".'
)


@dataclass(frozen=True)
class ModelSpec:
    """Model entry loaded from configs/models.yaml."""

    id: str
    display_name: str
    provider: str
    model_name: str
    env_key: str
    input_cost_per_1m: Decimal
    output_cost_per_1m: Decimal


def load_model_configs(path: Path = MODELS_CONFIG_PATH) -> tuple[Decimal, list[ModelSpec]]:
    """Load budget cap and model entries from configs/models.yaml."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    cap = Decimal(str(raw.get("budget_cap_usd", 10.0)))
    models = [
        ModelSpec(
            id=str(m["id"]),
            display_name=str(m["display_name"]),
            provider=str(m["provider"]),
            model_name=str(m["model_name"]),
            env_key=str(m.get("env_key", "")),
            input_cost_per_1m=Decimal(str(m.get("input_cost_per_1m", 0))),
            output_cost_per_1m=Decimal(str(m.get("output_cost_per_1m", 0))),
        )
        for m in raw.get("models", [])
    ]
    return cap, models


def prompt_hash(question: str) -> str:
    """Stable hash of system prompt + question for disk caching."""
    h = hashlib.sha256()
    h.update(SYSTEM_PROMPT.encode("utf-8"))
    h.update(b"\n")
    h.update(question.encode("utf-8"))
    return h.hexdigest()[:16]


def parse_model_json(
    raw_text: str,
) -> tuple[str | list[str] | bool | Decimal | None, str | None, float | None, str | None]:
    """Parse strict or markdown-fenced JSON response into typed ModelResult fields."""
    text = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidate = fence.group(1) if fence else text
    if not candidate.startswith("{"):
        brace = re.search(r"\{.*\}", candidate, re.S)
        if brace:
            candidate = brace.group(0)
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError as exc:
        return None, None, None, f"malformed_json: {exc.msg}"

    if not isinstance(data, dict) or "answer" not in data:
        return None, None, None, "missing_answer_key"

    ans = data["answer"]
    parsed_ans: str | list[str] | bool | Decimal | None
    if isinstance(ans, bool):
        parsed_ans = ans
    elif isinstance(ans, (int, float)):
        parsed_ans = Decimal(str(ans))
    elif isinstance(ans, list):
        parsed_ans = [str(x) for x in ans]
    elif ans is None:
        parsed_ans = None
    else:
        parsed_ans = str(ans)

    unit = str(data["unit"]) if data.get("unit") is not None else None
    conf_raw = data.get("confidence")
    conf: float | None = None
    if isinstance(conf_raw, (int, float)) and not isinstance(conf_raw, bool):
        conf = max(0.0, min(1.0, float(conf_raw)))
    return parsed_ans, unit, conf, None


def _encode_image_b64(path: Path) -> tuple[str, str]:
    suffix = path.suffix.lower()
    mime = "image/jpeg" if suffix in (".jpg", ".jpeg") else "image/png"
    return mime, base64.b64encode(path.read_bytes()).decode("ascii")


def _estimate_cost(spec: ModelSpec, in_tok: int, out_tok: int) -> Decimal:
    in_cost = Decimal(in_tok) * spec.input_cost_per_1m / Decimal("1000000")
    out_cost = Decimal(out_tok) * spec.output_cost_per_1m / Decimal("1000000")
    return (in_cost + out_cost).quantize(Decimal("0.000001"))


class ModelAdapter:
    """Async adapter supporting Gemini, OpenAI, Anthropic, OpenRouter, and local OCR baseline."""

    def __init__(
        self,
        spec: ModelSpec,
        api_key: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        load_dotenv()
        self.spec = spec
        self.api_key = (
            api_key
            if api_key is not None
            else (os.getenv(spec.env_key) or "").strip()
            if spec.env_key
            else ""
        )
        self._transport = transport

    def is_available(self) -> bool:
        """Return True if the adapter can execute (local or API key configured)."""
        if self.spec.provider == "local_ocr":
            return True
        return bool(self.api_key)

    async def answer(self, task: Task) -> ModelResult:
        """Query the model for a single Task and return a structured ModelResult."""
        t0 = time.perf_counter()
        if self.spec.provider == "local_ocr":
            return self._run_local_ocr(task, t0)

        images = [Path(task.image_path)]
        if task.secondary_image_path:
            images.append(Path(task.secondary_image_path))

        async with httpx.AsyncClient(timeout=45.0, transport=self._transport) as client:
            if self.spec.provider == "gemini":
                raw_text, in_tok, out_tok = await self._call_gemini(client, images, task.question)
            elif self.spec.provider in ("openai", "openrouter"):
                raw_text, in_tok, out_tok = await self._call_openai_compat(
                    client, images, task.question
                )
            elif self.spec.provider == "anthropic":
                raw_text, in_tok, out_tok = await self._call_anthropic(
                    client, images, task.question
                )
            else:
                raise ValueError(f"Unsupported provider: {self.spec.provider}")

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        parsed_ans, parsed_unit, conf, parse_err = parse_model_json(raw_text)
        return ModelResult(
            task_id=task.id,
            model_id=self.spec.id,
            raw_response=raw_text,
            parsed_answer=parsed_ans,
            parsed_unit=parsed_unit,
            confidence=conf,
            latency_ms=latency_ms,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_usd=_estimate_cost(self.spec, in_tok, out_tok),
            error=parse_err,
            recorded_at=datetime.now(tz=UTC),
        )

    def _run_local_ocr(self, task: Task, t0: float) -> ModelResult:
        """Zero-cost RapidOCR heuristic baseline for offline benchmarking."""
        text = extract_text_from_image(Path(task.image_path))
        nut = parse_nutrition_from_ocr_text(text)
        ans: Any = "NOT_VISIBLE"
        unit: str | None = None
        conf = 0.35

        if task.template_id in (
            "lookup_sugar_100g",
            "multi_hi_sugar_100g",
            "multi_te_sugar_100g",
            "adv_misleading_prefix",
        ):
            if "total_sugars" in nut:
                ans = float(nut["total_sugars"])
                unit = "g"
                conf = 0.72
        elif task.template_id == "arith_energy_kj" and "energy_kcal" in nut:
            ans = round(float(nut["energy_kcal"]) * 4.184, 1)
            unit = "kJ"
            conf = 0.65
        elif task.template_id == "lookup_fssai":
            m = re.search(r"\b([12]\d{13})\b", text)
            if m:
                ans = m.group(1)
                conf = 0.85
        elif task.template_id == "lookup_mrp":
            m = re.search(r"(?:MRP|₹|Rs\.?)[^\d\n]{0,12}(\d+(?:\.\d{1,2})?)", text, re.I)
            if m:
                ans = float(m.group(1))
                unit = "INR"
                conf = 0.7
        elif task.template_id == "bill_gstin":
            m = re.search(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b", text)
            if m:
                ans = m.group(1)
                conf = 0.85
        elif task.template_id == "bill_total_after_roundoff":
            m = re.search(r"GRAND\s*TOTAL[^\d\n]{0,10}(\d+(?:\.\d{1,2})?)", text, re.I)
            if m:
                ans = float(m.group(1))
                unit = "INR"
                conf = 0.75
        elif task.template_id == "threshold_high_sugar_ukfsa" and "total_sugars" in nut:
            ans = nut["total_sugars"] > Decimal("22.5")
            conf = 0.68
        elif task.template_id == "additive_list_ins":
            codes = sorted(set(re.findall(r"INS\s*\d{3,4}(?:\([ivx]+\))?", text, re.I)))
            ans = codes
            conf = 0.6
        elif not text.strip():
            ans = "NOT_VISIBLE"
            conf = 0.5

        raw_json = json.dumps({"answer": ans, "unit": unit, "confidence": conf})
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        parsed_ans, parsed_unit, parsed_conf, err = parse_model_json(raw_json)
        return ModelResult(
            task_id=task.id,
            model_id=self.spec.id,
            raw_response=raw_json,
            parsed_answer=parsed_ans,
            parsed_unit=parsed_unit,
            confidence=parsed_conf,
            latency_ms=latency_ms,
            input_tokens=0,
            output_tokens=0,
            cost_usd=Decimal("0"),
            error=err,
            recorded_at=datetime.now(tz=UTC),
        )

    async def _call_gemini(
        self, client: httpx.AsyncClient, images: list[Path], question: str
    ) -> tuple[str, int, int]:
        parts: list[dict[str, Any]] = []
        for idx, p in enumerate(images):
            if len(images) > 1:
                parts.append({"text": f"Image {'A' if idx == 0 else 'B'}:"})
            mime, b64 = _encode_image_b64(p)
            parts.append({"inline_data": {"mime_type": mime, "data": b64}})
        parts.append({"text": f"{SYSTEM_PROMPT}\n\nQuestion: {question}"})

        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.spec.model_name}:generateContent"
        )
        resp = await client.post(
            url,
            params={"key": self.api_key},
            json={
                "contents": [{"parts": parts}],
                "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
            },
        )
        resp.raise_for_status()
        data = resp.json()
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        usage = data.get("usageMetadata", {})
        return (
            str(text),
            int(usage.get("promptTokenCount", 0)),
            int(usage.get("candidatesTokenCount", 0)),
        )

    async def _call_openai_compat(
        self, client: httpx.AsyncClient, images: list[Path], question: str
    ) -> tuple[str, int, int]:
        content: list[dict[str, Any]] = [{"type": "text", "text": f"Question: {question}"}]
        for idx, p in enumerate(images):
            if len(images) > 1:
                content.append({"type": "text", "text": f"Image {'A' if idx == 0 else 'B'}:"})
            mime, b64 = _encode_image_b64(p)
            content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})

        base = (
            "https://openrouter.ai/api/v1/chat/completions"
            if self.spec.provider == "openrouter"
            else "https://api.openai.com/v1/chat/completions"
        )
        resp = await client.post(
            base,
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.spec.model_name,
                "temperature": 0.0,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": content},
                ],
            },
        )
        resp.raise_for_status()
        data = resp.json()
        text = data["choices"][0]["message"]["content"]
        usage = data.get("usage", {})
        return str(text), int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))

    async def _call_anthropic(
        self, client: httpx.AsyncClient, images: list[Path], question: str
    ) -> tuple[str, int, int]:
        content: list[dict[str, Any]] = []
        for idx, p in enumerate(images):
            if len(images) > 1:
                content.append({"type": "text", "text": f"Image {'A' if idx == 0 else 'B'}:"})
            mime, b64 = _encode_image_b64(p)
            content.append(
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": mime, "data": b64},
                }
            )
        content.append({"type": "text", "text": f"Question: {question}"})

        resp = await client.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
            },
            json={
                "model": self.spec.model_name,
                "max_tokens": 256,
                "temperature": 0.0,
                "system": SYSTEM_PROMPT,
                "messages": [{"role": "user", "content": content}],
            },
        )
        resp.raise_for_status()
        data = resp.json()
        text = data["content"][0]["text"]
        usage = data.get("usage", {})
        return str(text), int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0))

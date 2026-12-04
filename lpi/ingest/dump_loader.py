"""Parquet/JSONL dump loader filtering Open Food Facts products for India."""

from __future__ import annotations

import gzip
import io
import json
from collections import OrderedDict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pyarrow as pa
import pyarrow.parquet as pq
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

HF_FOOD_PARQUET_URL = (
    "https://huggingface.co/datasets/openfoodfacts/product-database/resolve/main/food.parquet"
)

SELECT_COLUMNS = [
    "code",
    "product_name",
    "brands",
    "categories",
    "categories_tags",
    "countries_tags",
    "nutriments",
    "ingredients_text",
    "additives_tags",
    "allergens_tags",
    "serving_size",
    "serving_quantity",
    "images",
    "photographers",
    "last_modified_t",
]


class HTTPRangeFile(io.RawIOBase):
    """Seekable read-only file backed by block-buffered HTTP Range requests."""

    def __init__(
        self,
        url: str,
        timeout: float = 45.0,
        block_size: int = 2 * 1024 * 1024,
        max_blocks: int = 32,
    ) -> None:
        self._client = httpx.Client(
            follow_redirects=True,
            timeout=timeout,
            headers={"User-Agent": "LabelPadhegaIndia/0.1 (parquet-range-reader)"},
        )
        head = self._client.head(url)
        head.raise_for_status()
        self.url = str(head.url)
        self.size = int(head.headers["content-length"])
        self._pos = 0
        self._block_size = block_size
        self._max_blocks = max_blocks
        self._blocks: OrderedDict[int, bytes] = OrderedDict()

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            self._pos = offset
        elif whence == io.SEEK_CUR:
            self._pos += offset
        elif whence == io.SEEK_END:
            self._pos = self.size + offset
        else:
            raise ValueError(f"Invalid whence: {whence}")
        self._pos = max(0, min(self._pos, self.size))
        return self._pos

    def tell(self) -> int:
        return self._pos

    @retry(
        retry=retry_if_exception_type(
            (httpx.ConnectTimeout, httpx.ReadTimeout, httpx.ConnectError)
        ),
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        reraise=True,
    )
    def _fetch_range(self, start: int, end: int) -> bytes:
        resp = self._client.get(self.url, headers={"Range": f"bytes={start}-{end}"})
        resp.raise_for_status()
        return resp.content

    def _get_block(self, block_idx: int) -> bytes:
        cached = self._blocks.get(block_idx)
        if cached is not None:
            self._blocks.move_to_end(block_idx)
            return cached
        start = block_idx * self._block_size
        end = min(start + self._block_size - 1, self.size - 1)
        data = self._fetch_range(start, end)
        self._blocks[block_idx] = data
        if len(self._blocks) > self._max_blocks:
            self._blocks.popitem(last=False)
        return data

    def readinto(self, buffer: Any) -> int:
        n = len(buffer)
        if self._pos >= self.size or n == 0:
            return 0
        copied = 0
        while copied < n and self._pos < self.size:
            block_idx = self._pos // self._block_size
            block_off = self._pos % self._block_size
            block = self._get_block(block_idx)
            take = min(n - copied, len(block) - block_off)
            if take <= 0:
                break
            buffer[copied : copied + take] = block[block_off : block_off + take]
            copied += take
            self._pos += take
        return copied

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            size = self.size - self._pos
        buf = bytearray(size)
        got = self.readinto(buf)
        return bytes(buf[:got])

    def close(self) -> None:
        self._client.close()
        super().close()


def _prioritised_row_groups(pf: pq.ParquetFile) -> list[int]:
    """Order row groups so GS1 India ('890...') barcodes are scanned first."""
    schema_names = pf.schema_arrow.names
    code_idx = schema_names.index("code") if "code" in schema_names else None
    india_first: list[int] = []
    rest: list[int] = []
    for rg in range(pf.num_row_groups):
        prioritise = False
        if code_idx is not None:
            col_meta = pf.metadata.row_group(rg).column(code_idx)
            stats = col_meta.statistics
            if stats is not None and stats.has_min_max:
                min_val = str(stats.min)
                max_val = str(stats.max)
                if min_val <= "8909999999999" and max_val >= "890":
                    prioritise = True
        if prioritise:
            india_first.append(rg)
        else:
            rest.append(rg)
    return india_first + list(reversed(rest))


def _has_nutrition_image(images: Any) -> bool:
    if not isinstance(images, list):
        return False
    return any(
        isinstance(img, dict)
        and str(img.get("key") or "").startswith("nutrition")
        and img.get("rev") is not None
        for img in images
    )


def filter_india_rows(
    rows: list[dict[str, Any]],
    require_nutrition_image: bool = False,
) -> list[dict[str, Any]]:
    """Keep rows tagged with en:india that have non-empty nutriments and product_name."""
    out: list[dict[str, Any]] = []
    for row in rows:
        countries = row.get("countries_tags") or []
        if "en:india" not in countries:
            continue
        if not row.get("nutriments") or not row.get("product_name"):
            continue
        if require_nutrition_image and not _has_nutrition_image(row.get("images")):
            continue
        out.append(row)
    return out


def stream_hf_india_products(
    limit: int = 300,
    max_row_groups: int = 120,
    require_nutrition_image: bool = True,
    url: str = HF_FOOD_PARQUET_URL,
) -> tuple[list[dict[str, Any]], pa.Schema]:
    """Stream Indian products from the remote Open Food Facts Hugging Face Parquet."""
    rf = HTTPRangeFile(url)
    try:
        pf = pq.ParquetFile(rf)
        available = set(pf.schema_arrow.names)
        cols = [c for c in SELECT_COLUMNS if c in available]
        selected_rows: list[dict[str, Any]] = []
        seen_codes: set[str] = set()
        scanned = 0

        for rg in _prioritised_row_groups(pf):
            if scanned >= max_row_groups or len(selected_rows) >= limit:
                break
            scanned += 1
            try:
                countries_tbl = pf.read_row_group(rg, columns=["countries_tags"])
                mask = [
                    bool(c and "en:india" in c) for c in countries_tbl["countries_tags"].to_pylist()
                ]
                if not any(mask):
                    continue
                rg_tbl = pf.read_row_group(rg, columns=cols)
            except httpx.HTTPError:
                # Preserve all gathered rows if a remote range request times out mid-stream.
                break
            for row, is_india in zip(rg_tbl.to_pylist(), mask, strict=True):
                if not is_india:
                    continue
                code = str(row.get("code") or "").strip()
                if not code or code in seen_codes:
                    continue
                if not row.get("nutriments") or not row.get("product_name"):
                    continue
                if require_nutrition_image and not _has_nutrition_image(row.get("images")):
                    continue
                seen_codes.add(code)
                selected_rows.append(row)
                if len(selected_rows) >= limit:
                    break

        sub_schema = pa.schema([pf.schema_arrow.field(c) for c in cols])
        return selected_rows, sub_schema
    finally:
        rf.close()


def iter_local_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    """Iterate JSON objects from a local .jsonl or .jsonl.gz OFF dump."""
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            text = line.strip()
            if not text:
                continue
            obj = json.loads(text)
            if isinstance(obj, dict):
                yield obj


def load_local_parquet(path: Path) -> list[dict[str, Any]]:
    """Load rows from a local Parquet file as Python dicts."""
    table = pq.read_table(path)
    return table.to_pylist()


def save_off_india_outputs(
    rows: list[dict[str, Any]],
    schema: pa.Schema | None = None,
    raw_parquet: Path = Path("data/raw/off_india.parquet"),
    sample_parquet: Path = Path("data/real/off_india_sample.parquet"),
    sample_jsonl: Path = Path("data/real/off_india_sample.jsonl"),
    sample_size: int = 200,
) -> tuple[Path, Path, Path]:
    """Write slim Parquet dump (gitignored) and committed 200-row sample."""
    raw_parquet.parent.mkdir(parents=True, exist_ok=True)
    sample_parquet.parent.mkdir(parents=True, exist_ok=True)

    table = pa.Table.from_pylist(rows, schema=schema) if schema else pa.Table.from_pylist(rows)
    pq.write_table(table, raw_parquet, compression="zstd")

    sample_rows = rows[:sample_size]
    sample_table = (
        pa.Table.from_pylist(sample_rows, schema=schema)
        if schema
        else pa.Table.from_pylist(sample_rows)
    )
    pq.write_table(sample_table, sample_parquet, compression="zstd")

    with sample_jsonl.open("w", encoding="utf-8") as fh:
        for row in sample_rows:
            fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")

    return raw_parquet, sample_parquet, sample_jsonl

"""Robots.txt checker and ethical source-audit report generator."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

IST = timezone(timedelta(hours=5, minutes=30))

DEFAULT_RETAIL_TARGETS: list[tuple[str, str, str, str]] = [
    (
        "Open Food Facts (API/Dump)",
        "https://world.openfoodfacts.org/robots.txt",
        "/api/v2/search",
        "ODbL 1.0 / DbCL 1.0 / CC BY-SA images; bulk dump & documented API allowed",
    ),
    (
        "BigBasket",
        "https://www.bigbasket.com/robots.txt",
        "/pd/",
        "ToS prohibits automated scraping; proprietary product photos",
    ),
    (
        "Blinkit",
        "https://blinkit.com/robots.txt",
        "/prn/",
        "ToS prohibits automated scraping; proprietary product photos",
    ),
    (
        "Amazon India",
        "https://www.amazon.in/robots.txt",
        "/dp/",
        "Conditions of Use prohibit data mining/scraping; proprietary images",
    ),
    (
        "JioMart",
        "https://www.jiomart.com/robots.txt",
        "/p/",
        "ToS restricts automated extraction; proprietary images",
    ),
    (
        "Swiggy Instamart",
        "https://www.swiggy.com/robots.txt",
        "/instamart",
        "ToS prohibits automated scraping; proprietary images",
    ),
    (
        "Zepto",
        "https://www.zeptonow.com/robots.txt",
        "/pn/",
        "ToS prohibits automated extraction; proprietary images",
    ),
]


@dataclass(frozen=True)
class RobotsAuditResult:
    """Result of checking robots.txt for a single site and sample path."""

    name: str
    robots_url: str
    sample_path: str
    status_code: int | None
    allowed_sample_path: bool
    disallow_rules_count: int
    crawl_delay: float | None
    notes: str
    tos_and_licence: str = "Verify Terms of Service before any collection"


def parse_robots_text(
    name: str,
    robots_url: str,
    sample_path: str,
    robots_txt: str,
    user_agent: str = "LabelPadhegaIndia",
    status_code: int = 200,
    tos_and_licence: str = "Verify Terms of Service before any collection",
) -> RobotsAuditResult:
    """Parse a robots.txt payload without network access."""
    parser = RobotFileParser()
    parser.set_url(robots_url)
    lines = robots_txt.splitlines()
    parser.parse(lines)

    parsed_url = urlparse(robots_url)
    base = f"{parsed_url.scheme}://{parsed_url.netloc}"
    full_sample = f"{base}{sample_path}"
    allowed = parser.can_fetch(user_agent, full_sample) and parser.can_fetch("*", full_sample)
    disallow_count = sum(1 for ln in lines if ln.strip().lower().startswith("disallow:"))
    delay = parser.crawl_delay(user_agent) or parser.crawl_delay("*")
    delay_float = float(delay) if delay is not None else None
    notes = "Sample path allowed by robots.txt" if allowed else "Disallowed by robots.txt"
    return RobotsAuditResult(
        name=name,
        robots_url=robots_url,
        sample_path=sample_path,
        status_code=status_code,
        allowed_sample_path=allowed,
        disallow_rules_count=disallow_count,
        crawl_delay=delay_float,
        notes=notes,
        tos_and_licence=tos_and_licence,
    )


def check_robots_url(
    name: str,
    robots_url: str,
    sample_path: str,
    user_agent: str = "LabelPadhegaIndia/0.1",
    timeout: float = 10.0,
    tos_and_licence: str = "Verify Terms of Service before any collection",
) -> RobotsAuditResult:
    """Fetch robots.txt once politely and evaluate sample_path permissions."""
    try:
        resp = httpx.get(
            robots_url,
            headers={"User-Agent": user_agent},
            follow_redirects=True,
            timeout=timeout,
        )
        if resp.status_code >= 400:
            return RobotsAuditResult(
                name=name,
                robots_url=robots_url,
                sample_path=sample_path,
                status_code=resp.status_code,
                allowed_sample_path=False,
                disallow_rules_count=0,
                crawl_delay=None,
                notes=f"HTTP {resp.status_code} (treat as disallowed / bot-gated; do not scrape)",
                tos_and_licence=tos_and_licence,
            )
        return parse_robots_text(
            name=name,
            robots_url=robots_url,
            sample_path=sample_path,
            robots_txt=resp.text,
            user_agent=user_agent,
            status_code=resp.status_code,
            tos_and_licence=tos_and_licence,
        )
    except httpx.HTTPError as exc:
        return RobotsAuditResult(
            name=name,
            robots_url=robots_url,
            sample_path=sample_path,
            status_code=None,
            allowed_sample_path=False,
            disallow_rules_count=0,
            crawl_delay=None,
            notes=f"Fetch error ({type(exc).__name__}); treat as off-limits",
            tos_and_licence=tos_and_licence,
        )


def write_source_audit_doc(
    results: list[RobotsAuditResult],
    out_path: Path = Path("docs/source-audit.md"),
) -> Path:
    """Write docs/source-audit.md summarising robots.txt and ToS ethics posture."""
    now_ist = datetime.now(tz=IST).isoformat(timespec="seconds")
    lines = [
        "# Real-Label Source Audit (`robots.txt` & Licensing Ethics)",
        "",
        f"Audited at: `{now_ist}`",
        "",
        "## Policy",
        "",
        "- **Primary & Active Source:** **Open Food Facts (OFF)** "
        "(ODbL 1.0 database, DbCL 1.0 contents, CC BY-SA 3.0+ product images; "
        "ingested via bulk Hugging Face Parquet dump; `robots.txt` restricts generic "
        "crawling on `/api/`).",
        "- **Retail Sites:** Disabled by default. Even where `robots.txt` does not block "
        "individual product URLs, retail Terms of Service prohibit automated scraping/data "
        "mining and product images are proprietary. No scraping, login, or anti-bot bypass "
        "is performed.",
        "",
        "## `robots.txt` & ToS Check Summary",
        "",
        "| Source | `robots.txt` | HTTP | Sample Path | "
        "`robots.txt` Allowed? | Disallow Rules | ToS & Image Licence |",
        "|---|---|---|---|---|---|---|",
    ]
    for res in results:
        status = str(res.status_code) if res.status_code is not None else "ERR"
        allowed_str = "Yes" if res.allowed_sample_path else "No"
        lines.append(
            f"| {res.name} | {res.robots_url} | {status} | `{res.sample_path}` | "
            f"{allowed_str} | {res.disallow_rules_count} | {res.tos_and_licence} |"
        )
    lines.extend(
        [
            "",
            "## Decision",
            "",
            "The **real-label lane uses Open Food Facts exclusively** (via open Parquet dump), "
            "preserving open licensing (ODbL / CC BY-SA) and full provenance. Retail sites "
            "remain off by default.",
            "",
        ]
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path

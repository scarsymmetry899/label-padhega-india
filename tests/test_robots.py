"""Offline tests for robots.txt parser and source-audit report writer."""

from __future__ import annotations

from pathlib import Path

from lpi.ingest.robots import parse_robots_text, write_source_audit_doc


def test_parse_robots_disallow_and_allow() -> None:
    disallowed = parse_robots_text(
        name="ExampleMart",
        robots_url="https://examplemart.in/robots.txt",
        sample_path="/pd/",
        robots_txt="User-agent: *\nDisallow: /pd/\nCrawl-delay: 5\n",
    )
    assert disallowed.allowed_sample_path is False
    assert disallowed.disallow_rules_count == 1
    assert disallowed.crawl_delay == 5.0

    allowed = parse_robots_text(
        name="OpenSourceDB",
        robots_url="https://world.openfoodfacts.org/robots.txt",
        sample_path="/api/v2/search",
        robots_txt="User-agent: *\nDisallow: /cgi/\n",
    )
    assert allowed.allowed_sample_path is True
    assert allowed.disallow_rules_count == 1


def test_write_source_audit_doc(tmp_path: Path) -> None:
    res = parse_robots_text(
        name="RetailSite",
        robots_url="https://retail.example/robots.txt",
        sample_path="/p/",
        robots_txt="User-agent: *\nDisallow: /\n",
    )
    out = write_source_audit_doc([res], out_path=tmp_path / "source-audit.md")
    text = out.read_text(encoding="utf-8")
    assert "RetailSite" in text
    assert "Open Food Facts" in text

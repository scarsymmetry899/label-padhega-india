# Real-Label Source Audit (`robots.txt` & Licensing Ethics)

Audited at: `2026-12-01T00:28:51+05:30`

## Policy

- **Primary & Active Source:** **Open Food Facts (OFF)** (ODbL 1.0 database, DbCL 1.0 contents, CC BY-SA 3.0+ product images; ingested via bulk Hugging Face Parquet dump; `robots.txt` restricts generic crawling on `/api/`).
- **Retail Sites:** Disabled by default. Even where `robots.txt` does not block individual product URLs, retail Terms of Service prohibit automated scraping/data mining and product images are proprietary. No scraping, login, or anti-bot bypass is performed.

## `robots.txt` & ToS Check Summary

| Source | `robots.txt` | HTTP | Sample Path | `robots.txt` Allowed? | Disallow Rules | ToS & Image Licence |
|---|---|---|---|---|---|---|
| Open Food Facts (API/Dump) | https://world.openfoodfacts.org/robots.txt | 200 | `/api/v2/search` | No | 50 | ODbL 1.0 / DbCL 1.0 / CC BY-SA images; bulk dump & documented API allowed |
| BigBasket | https://www.bigbasket.com/robots.txt | 200 | `/pd/` | Yes | 28 | ToS prohibits automated scraping; proprietary product photos |
| Blinkit | https://blinkit.com/robots.txt | 200 | `/prn/` | Yes | 17 | ToS prohibits automated scraping; proprietary product photos |
| Amazon India | https://www.amazon.in/robots.txt | 200 | `/dp/` | Yes | 248 | Conditions of Use prohibit data mining/scraping; proprietary images |
| JioMart | https://www.jiomart.com/robots.txt | 200 | `/p/` | Yes | 166 | ToS restricts automated extraction; proprietary images |
| Swiggy Instamart | https://www.swiggy.com/robots.txt | 200 | `/instamart` | Yes | 19 | ToS prohibits automated scraping; proprietary images |
| Zepto | https://www.zeptonow.com/robots.txt | 200 | `/pn/` | Yes | 0 | ToS prohibits automated extraction; proprietary images |

## Decision

The **real-label lane uses Open Food Facts exclusively** (via open Parquet dump), preserving open licensing (ODbL / CC BY-SA) and full provenance. Retail sites remain off by default.

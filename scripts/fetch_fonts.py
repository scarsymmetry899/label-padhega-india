"""Download and SHA-256 verify self-hosted OFL fonts for deterministic rendering."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import shutil
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RENDER_FONTS_DIR = ROOT / "lpi" / "render" / "fonts"
WEB_FONTS_DIR = ROOT / "web" / "static" / "fonts"
CHECKSUMS_FILE = RENDER_FONTS_DIR / "checksums.json"

DIRECT_FONTS: dict[str, str] = {
    "Baloo2.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/baloo2/Baloo2%5Bwght%5D.ttf",
    "BalooTammudu2.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/balootammudu2/BalooTammudu2%5Bwght%5D.ttf",
    "Inter.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/inter/Inter%5Bopsz%2Cwght%5D.ttf",
    "NotoSansDevanagari.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/notosansdevanagari/NotoSansDevanagari%5Bwdth%2Cwght%5D.ttf",
    "NotoSansTelugu.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/notosanstelugu/NotoSansTelugu%5Bwdth%2Cwght%5D.ttf",
    "JetBrainsMono.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/jetbrainsmono/JetBrainsMono%5Bwght%5D.ttf",
    "Kalam-Regular.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/kalam/Kalam-Regular.ttf",
    "Kalam-Bold.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/kalam/Kalam-Bold.ttf",
    "RobotoCondensed.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/robotocondensed/RobotoCondensed%5Bwght%5D.ttf",
}

LIBERATION_TAR_URL = (
    "https://github.com/liberationfonts/liberation-fonts/files/7261482/"
    "liberation-fonts-ttf-2.1.5.tar.gz"
)
LIBERATION_FILES = {
    "LiberationSans-Regular.ttf",
    "LiberationSans-Bold.ttf",
}


def sha256_bytes(data: bytes) -> str:
    """Compute hex SHA-256 digest for raw bytes."""
    return hashlib.sha256(data).hexdigest()


def download_bytes(url: str) -> bytes:
    """Download a URL with a polite User-Agent."""
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "LabelPadhegaIndia/0.1 (font-setup)"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return bytes(resp.read())


def verify_or_fetch(write_lock: bool = False) -> dict[str, str]:
    """Ensure all fonts exist in render and web directories and match SHA-256 checksums."""
    RENDER_FONTS_DIR.mkdir(parents=True, exist_ok=True)
    WEB_FONTS_DIR.mkdir(parents=True, exist_ok=True)

    expected: dict[str, str] = {}
    if CHECKSUMS_FILE.exists() and not write_lock:
        expected = json.loads(CHECKSUMS_FILE.read_text(encoding="utf-8"))

    actual: dict[str, str] = {}

    for filename, url in DIRECT_FONTS.items():
        dest = RENDER_FONTS_DIR / filename
        if dest.exists() and filename in expected:
            digest = sha256_bytes(dest.read_bytes())
            if digest == expected[filename]:
                actual[filename] = digest
                shutil.copy2(dest, WEB_FONTS_DIR / filename)
                continue
        data = download_bytes(url)
        digest = sha256_bytes(data)
        if filename in expected and digest != expected[filename]:
            raise RuntimeError(
                f"SHA-256 mismatch for {filename}: got {digest}, expected {expected[filename]}"
            )
        dest.write_bytes(data)
        shutil.copy2(dest, WEB_FONTS_DIR / filename)
        actual[filename] = digest

    need_liberation = any(
        not (RENDER_FONTS_DIR / name).exists()
        or name not in expected
        or sha256_bytes((RENDER_FONTS_DIR / name).read_bytes()) != expected[name]
        for name in LIBERATION_FILES
    )
    if need_liberation:
        archive_bytes = download_bytes(LIBERATION_TAR_URL)
        with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as tf:
            for member in tf.getmembers():
                basename = Path(member.name).name
                if basename in LIBERATION_FILES and member.isfile():
                    extracted = tf.extractfile(member)
                    if extracted is None:
                        continue
                    data = extracted.read()
                    digest = sha256_bytes(data)
                    if basename in expected and digest != expected[basename]:
                        raise RuntimeError(
                            f"SHA-256 mismatch for {basename}: "
                            f"got {digest}, expected {expected[basename]}"
                        )
                    (RENDER_FONTS_DIR / basename).write_bytes(data)
                    shutil.copy2(RENDER_FONTS_DIR / basename, WEB_FONTS_DIR / basename)
                    actual[basename] = digest
    else:
        for name in LIBERATION_FILES:
            dest = RENDER_FONTS_DIR / name
            actual[name] = sha256_bytes(dest.read_bytes())
            shutil.copy2(dest, WEB_FONTS_DIR / name)

    if write_lock or not CHECKSUMS_FILE.exists():
        CHECKSUMS_FILE.write_text(
            json.dumps(actual, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )

    return actual


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch and verify self-hosted OFL fonts.")
    parser.add_argument(
        "--write-lock",
        action="store_true",
        help="Update lpi/render/fonts/checksums.json from downloaded fonts.",
    )
    args = parser.parse_args()
    checksums = verify_or_fetch(write_lock=args.write_lock)
    print(f"Verified {len(checksums)} fonts in {RENDER_FONTS_DIR} and {WEB_FONTS_DIR}")


if __name__ == "__main__":
    main()

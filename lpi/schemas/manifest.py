"""Pydantic v2 schema for packaged task bundles and integrity manifests."""

from __future__ import annotations

from datetime import datetime

from pydantic import Field

from lpi.schemas.common import Family, StrictModel


class PackageFileEntry(StrictModel):
    """Checksummed file entry inside a generated task package."""

    path: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size_bytes: int = Field(ge=0)


class Manifest(StrictModel):
    """Top-level manifest for a reproducible LPI task package."""

    package_name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    schema_version: str = Field(default="0.1.0", min_length=1)
    seed: int = Field(ge=0)
    git_sha: str = Field(min_length=1)
    created_at: datetime
    total_tasks: int = Field(ge=0)
    synthetic_tasks: int = Field(ge=0)
    real_tasks: int = Field(ge=0)
    family_counts: dict[Family, int] = Field(default_factory=dict)
    licence_notes: str = Field(min_length=1)
    files: list[PackageFileEntry] = Field(default_factory=list)

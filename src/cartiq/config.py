"""Project settings and file paths, read from environment variables / .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")


def _path_from_env(var: str, default: str) -> Path:
    """Resolve a path setting; relative paths are relative to the project root."""
    path = Path(os.getenv(var, default))
    return path if path.is_absolute() else PROJECT_ROOT / path


@dataclass(frozen=True)
class LakePaths:
    """Locations of each medallion layer inside one lake root folder."""

    root: Path

    @property
    def bronze(self) -> Path:
        return self.root / "bronze"

    @property
    def silver(self) -> Path:
        return self.root / "silver"

    @property
    def gold(self) -> Path:
        return self.root / "gold"

    @property
    def rejects(self) -> Path:
        return self.root / "silver" / "_rejects"

    @property
    def dq_results(self) -> Path:
        return self.root / "_dq" / "dq_results"

    def table(self, layer: str, name: str) -> Path:
        """Path of one table, e.g. table("gold", "fact_orders")."""
        return getattr(self, layer) / name


RAW_DATA_DIR = _path_from_env("RAW_DATA_DIR", "data/raw")
LAKE = LakePaths(_path_from_env("LAKE_DIR", "data/lake"))
DOCS_DIR = PROJECT_ROOT / "docs"

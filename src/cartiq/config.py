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
SNAPSHOT_DIR = _path_from_env("SNAPSHOT_DIR", "data/gold_snapshot")
SEMANTIC_DIR = _path_from_env("SEMANTIC_DIR", "semantic")
GLOSSARY_PATH = _path_from_env("GLOSSARY_PATH", "docs/business_glossary.md")
CHROMA_DIR = _path_from_env("CHROMA_DIR", "chroma")
REQUEST_LOG_PATH = _path_from_env("REQUEST_LOG_PATH", "logs/requests.sqlite")

# "onnx" = local MiniLM model (80 MB download on first use), "hash" = offline, for tests.
EMBEDDINGS = os.getenv("EMBEDDINGS", "onnx")

SQL_ROW_LIMIT = int(os.getenv("SQL_ROW_LIMIT", "1000"))
SQL_TIMEOUT_SECONDS = float(os.getenv("SQL_TIMEOUT_SECONDS", "15"))
MAX_SQL_ATTEMPTS = int(os.getenv("MAX_SQL_ATTEMPTS", "3"))


@dataclass(frozen=True)
class LLMSettings:
    """Which LLM to call. Everything comes from .env; no model name lives in the logic."""

    provider: str
    model: str
    api_key: str
    base_url: str | None = None
    api_version: str | None = None
    fallback_model: str | None = None
    # USD per million tokens, for the cost estimate in the request log.
    price_in: float = 0.0
    price_out: float = 0.0


DEFAULT_MODELS = {
    "anthropic": "claude-sonnet-5-6",
    "groq": "openai/gpt-oss-120b",
    "openai": "",
    "azure_openai": "",
}
BASE_URLS = {"groq": "https://api.groq.com/openai/v1"}


def llm_settings() -> LLMSettings:
    """Read the LLM settings at call time, so tests and the eval can override them."""
    provider = os.getenv("LLM_PROVIDER", "anthropic").lower()
    if provider not in DEFAULT_MODELS:
        raise ValueError(f"LLM_PROVIDER must be one of {sorted(DEFAULT_MODELS)}, got {provider!r}")
    model = os.getenv("LLM_MODEL") or DEFAULT_MODELS[provider]
    if provider == "azure_openai":
        model = os.getenv("AZURE_OPENAI_DEPLOYMENT", model)
    if not model:
        raise ValueError(f"Set LLM_MODEL in .env for provider {provider!r}")
    return LLMSettings(
        provider=provider,
        model=model,
        api_key=os.getenv(f"{provider.upper()}_API_KEY", ""),
        base_url=os.getenv("AZURE_OPENAI_ENDPOINT")
        if provider == "azure_openai"
        else BASE_URLS.get(provider),
        api_version=os.getenv("AZURE_OPENAI_API_VERSION"),
        fallback_model=os.getenv("LLM_FALLBACK_MODEL") or None,
        price_in=float(os.getenv("LLM_PRICE_IN") or 0),
        price_out=float(os.getenv("LLM_PRICE_OUT") or 0),
    )

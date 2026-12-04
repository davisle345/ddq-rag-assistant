"""Runtime settings, read once from environment variables (and `.env`).

Nothing about a real organisation lives in the code: the defaults describe the fictional company in the sample data.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _path(name: str, default: str) -> Path:
    path = Path(_env(name, default))
    return path if path.is_absolute() else ROOT / path


def _aliases(raw: str, short_name: str, domain: str) -> dict[str, str]:
    """"acme=Acme Analytics,acme.example=Acme Analytics" -> {"acme": "Acme Analytics", ...}."""
    pairs = dict(item.split("=", 1) for item in raw.split(",") if "=" in item)
    pairs = {k.strip().lower(): v.strip() for k, v in pairs.items() if k.strip()}
    return pairs or {domain.lower(): short_name}


@dataclass(frozen=True)
class Settings:
    company_name: str
    company_short_name: str
    company_domain: str
    founding_year: int
    aliases: dict[str, str]

    knowledge_base: Path
    policies_dir: Path
    output_dir: Path

    llm_provider: str          # "auto" | "bedrock" | "offline"
    bedrock_model_id: str
    aws_region: str
    aws_profile: str
    embedding_model: str

    host: str
    port: int
    retention_days: int
    workers: int = 4           # questions answered in parallel when filling a document

    @property
    def cache_dir(self) -> Path:
        return self.output_dir / "cache"

    @property
    def exports_dir(self) -> Path:
        return self.output_dir / "exports"

    @property
    def usage_db(self) -> Path:
        return self.output_dir / "usage.sqlite3"


def load_settings() -> Settings:
    short = _env("COMPANY_SHORT_NAME", "Acme Analytics")
    domain = _env("COMPANY_DOMAIN", "acme.example")
    return Settings(
        company_name=_env("COMPANY_NAME", "Acme Analytics, Inc."),
        company_short_name=short,
        company_domain=domain,
        founding_year=int(_env("COMPANY_FOUNDING_YEAR", "2010")),
        aliases=_aliases(_env("COMPANY_ALIASES"), short, domain),
        knowledge_base=_path("KNOWLEDGE_BASE_PATH", "data/sample_ddq_knowledge_base.csv"),
        policies_dir=_path("POLICIES_DIR", "data/policies"),
        output_dir=_path("OUTPUT_DIR", "generated"),
        llm_provider=_env("LLM_PROVIDER", "auto").lower(),
        bedrock_model_id=_env("BEDROCK_MODEL_ID", "us.anthropic.claude-sonnet-5-5"),
        aws_region=_env("AWS_REGION", "us-east-1"),
        aws_profile=_env("AWS_PROFILE_NAME"),
        embedding_model=_env("EMBEDDING_MODEL", "all-MiniLM-L6-v2"),
        host=_env("APP_HOST", "127.0.0.1"),
        port=int(_env("APP_PORT", "7860")),
        retention_days=int(_env("EXPORT_RETENTION_DAYS", "30")),
    )


settings = load_settings()

"""Alkalmazas-konfiguracio kornyezeti valtozokbol.

Minden beallitas `UNITRACK_` prefixszel olvasodik be, igy a kontenerben es a
Kubernetesben ugyanaz a nevkonvencio ervenyes. A titkok `SecretStr` tipusuak,
hogy a naplokban es a hibakovetesben ne jelenjenek meg vegul.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["local", "test", "dev", "prod"]
LogFormat = Literal["json", "console"]


class Settings(BaseSettings):
    """A futasi kornyezet teljes leirasa."""

    model_config = SettingsConfigDict(
        env_prefix="UNITRACK_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # -- Altalanos ----------------------------------------------------------
    env: Environment = "local"
    debug: bool = False
    log_level: str = "INFO"
    log_format: LogFormat = "json"
    service_name: str = "unitrack"
    release: str = Field(
        default="dev", description="Image tag / git sha, a naplokban es metrikakban"
    )

    # -- Biztonsag ----------------------------------------------------------
    secret_key: SecretStr = SecretStr("insecure-local-development-key-change-me")
    session_cookie_name: str = "unitrack_session"
    session_max_age_seconds: int = 60 * 60 * 24 * 14
    owner_email: str = "hallgato@example.test"
    owner_password_hash: str = ""
    ics_feed_token: SecretStr = SecretStr("")

    # -- Adatbazis ----------------------------------------------------------
    database_url: str = "postgresql+asyncpg://unitrack:unitrack@localhost:5432/unitrack"
    db_pool_size: int = 5
    db_max_overflow: int = 5
    db_statement_timeout_ms: int = 5_000

    # -- Redis / feladatsor -------------------------------------------------
    redis_url: str = "redis://localhost:6379/0"
    job_max_tries: int = 4
    job_timeout_seconds: int = 120

    # -- Objektumtar --------------------------------------------------------
    s3_endpoint_url: str = "http://localhost:9000"
    s3_region: str = "us-east-1"
    s3_bucket: str = "unitrack-files"
    s3_access_key: SecretStr = SecretStr("unitrack-local-dev")
    s3_secret_key: SecretStr = SecretStr("unitrack-local-dev")
    max_upload_bytes: int = 25 * 1024 * 1024

    # -- Kulso integracio ---------------------------------------------------
    github_api_url: str = "https://api.github.com"
    github_token: SecretStr = SecretStr("")
    github_timeout_seconds: float = 5.0
    github_sync_interval_minutes: int = 60
    github_stale_after_minutes: int = 180

    # -- Hibainjektalas (csak teszt- es chaos-futtatasokhoz) ----------------
    #  Vesszovel elvalasztott kapcsolok. Prod kornyezetben ures, es a
    #  `/readyz` figyelmeztet, ha megsem az. Lehetseges ertekek:
    #    github_500, github_rate_limit, github_timeout,
    #    storage_down, note_preview_fail, note_extract_fail
    fault_inject: str = ""

    # -- SLO celok (a /slo vegponton es a dashboardon jelenik meg) ----------
    slo_latency_target_ms: int = 200
    note_processing_target_seconds: int = 60

    @field_validator("log_level")
    @classmethod
    def _upper(cls, value: str) -> str:
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        normalized = value.upper()
        if normalized not in allowed:
            raise ValueError(f"ervenytelen log_level: {value!r}, varhato: {sorted(allowed)}")
        return normalized

    @property
    def faults(self) -> frozenset[str]:
        """Az aktiv hibainjektalasi kapcsolok."""
        return frozenset(item.strip() for item in self.fault_inject.split(",") if item.strip())

    def fault_active(self, name: str) -> bool:
        return name in self.faults

    @property
    def is_production(self) -> bool:
        return self.env == "prod"

    @property
    def sync_database_url(self) -> str:
        """Alembic es a mentesi szkriptek szinkron drivert hasznalnak."""
        return self.database_url.replace("+asyncpg", "+psycopg2").replace(
            "postgresql+psycopg2", "postgresql"
        )


@lru_cache
def get_settings() -> Settings:
    """A beallitasok egyszer olvasodnak be es cache-elve szolgalnak ki."""
    return Settings()

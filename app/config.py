import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values


ROOT = Path(__file__).resolve().parents[1]
CONFIG_VERSION = "1"
PROMPT_VERSION = "1"
SCHEMA_VERSION = "1"
MAX_ATTEMPTS = 3
TIMEOUT_SECONDS = 30
MAX_UPLOAD_BYTES = 5 * 1024 * 1024


@dataclass(frozen=True)
class Settings:
    provider: str = "mock"
    model: str = ""
    anthropic_api_key: str = field(default="", repr=False)
    openai_api_key: str = field(default="", repr=False)
    db_path: Path = ROOT / "rx-extract.sqlite3"

    def redact(self, value: str | None) -> str | None:
        if value is not None:
            for secret in sorted(
                {self.anthropic_api_key, self.openai_api_key} - {""}, key=len, reverse=True
            ):
                value = value.replace(secret, "[redacted]")
        return value


def load_settings() -> Settings:
    values = dotenv_values(ROOT / ".env", interpolate=False)

    def read(name: str, default: str = "") -> str:
        return (os.environ.get(name, values.get(name, default)) or "").strip()

    return Settings(
        provider=read("AI_PROVIDER", "mock").lower(),
        model=read("AI_MODEL"),
        anthropic_api_key=read("ANTHROPIC_API_KEY"),
        openai_api_key=read("OPENAI_API_KEY"),
        db_path=Path(read("RX_DB_PATH") or ROOT / "rx-extract.sqlite3"),
    )

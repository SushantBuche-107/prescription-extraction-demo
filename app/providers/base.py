from dataclasses import dataclass
from typing import Protocol

from app.intake import Document


@dataclass(frozen=True)
class ProviderReply:
    raw_text: str
    model: str
    model_version: str | None = None


class Provider(Protocol):
    name: str

    def extract(self, document: Document, prompt: str) -> ProviderReply: ...


class ProviderError(Exception):
    """Only fixed, display-safe details should be passed across the adapter boundary."""

    code = "PROVIDER_ERROR"

    def __init__(self, detail: str):
        super().__init__(f"{self.code}: {detail}")


class ProviderTimeout(ProviderError):
    code = "TIMEOUT"


class AuthenticationError(ProviderError):
    code = "AUTHENTICATION_ERROR"


class ConfigurationError(ProviderError):
    code = "CONFIGURATION_ERROR"

from base64 import b64encode

import anthropic

from app.config import TIMEOUT_SECONDS
from app.intake import Document
from app.providers.base import AuthenticationError, ConfigurationError, ProviderError, ProviderReply, ProviderTimeout
from app.schema import Extraction


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, model: str, api_key: str):
        self.model = model
        self._api_key = api_key

    def extract(self, document: Document, prompt: str) -> ProviderReply:
        if not self.model or not self._api_key:
            raise ConfigurationError("Set AI_MODEL and ANTHROPIC_API_KEY for Anthropic uploads.")
        if document.image_bytes is not None:
            content = [{
                "type": "image",
                "source": {"type": "base64", "media_type": document.mime,
                           "data": b64encode(document.image_bytes).decode("ascii")},
            }]
        else:
            content = [{"type": "text", "text": document.text or ""}]
        try:
            with anthropic.Anthropic(api_key=self._api_key, timeout=TIMEOUT_SECONDS, max_retries=0) as client:
                response = client.messages.create(
                    model=self.model, max_tokens=2048, system=prompt,
                    messages=[{"role": "user", "content": content}],
                    output_config={"format": {"type": "json_schema", "schema": Extraction.model_json_schema()}},
                )
        except anthropic.APITimeoutError:
            raise ProviderTimeout("The Anthropic request timed out.") from None
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
            raise AuthenticationError("Anthropic rejected the credentials or access.") from None
        except (anthropic.BadRequestError, anthropic.NotFoundError, anthropic.UnprocessableEntityError):
            raise ConfigurationError(
                "Anthropic rejected the request. Check AI_MODEL, model access, and input limits."
            ) from None
        except anthropic.APIError:
            raise ProviderError("The Anthropic API request failed.") from None
        if response.stop_reason == "refusal":
            raise ProviderError("Anthropic refused the extraction request.")
        if response.stop_reason == "max_tokens":
            raise ProviderError("Anthropic reached the output token limit.")
        raw = "".join(block.text for block in response.content if block.type == "text")
        return ProviderReply(raw, response.model, getattr(response, "model_version", None))

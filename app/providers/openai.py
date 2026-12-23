from base64 import b64encode

import openai

from app.config import TIMEOUT_SECONDS
from app.intake import Document
from app.providers.base import AuthenticationError, ConfigurationError, ProviderError, ProviderReply, ProviderTimeout
from app.schema import Extraction


class OpenAIProvider:
    name = "openai"

    def __init__(self, model: str, api_key: str):
        self.model = model
        self._api_key = api_key

    def extract(self, document: Document, prompt: str) -> ProviderReply:
        if not self.model or not self._api_key:
            raise ConfigurationError("Set AI_MODEL and OPENAI_API_KEY for OpenAI uploads.")
        if document.image_bytes is not None:
            encoded = b64encode(document.image_bytes).decode("ascii")
            content = [{
                "type": "input_image", "detail": "high",
                "image_url": f"data:{document.mime};base64,{encoded}",
            }]
        else:
            content = [{"type": "input_text", "text": document.text or ""}]
        try:
            with openai.OpenAI(api_key=self._api_key, timeout=TIMEOUT_SECONDS, max_retries=0) as client:
                response = client.responses.create(
                    model=self.model, instructions=prompt, store=False,
                    input=[{"role": "user", "content": content}], max_output_tokens=2048,
                    text={"format": {"type": "json_schema", "name": "prescription_extraction",
                                     "strict": True, "schema": Extraction.model_json_schema()}},
                )
        except openai.APITimeoutError:
            raise ProviderTimeout("The OpenAI request timed out.") from None
        except (openai.AuthenticationError, openai.PermissionDeniedError):
            raise AuthenticationError("OpenAI rejected the credentials or access.") from None
        except (openai.BadRequestError, openai.NotFoundError, openai.UnprocessableEntityError):
            raise ConfigurationError(
                "OpenAI rejected the request. Check AI_MODEL, model access, and input limits."
            ) from None
        except openai.APIError:
            raise ProviderError("The OpenAI API request failed.") from None
        if any(block.type == "refusal" for item in response.output if item.type == "message"
               for block in item.content):
            raise ProviderError("OpenAI refused the extraction request.")
        if response.status not in ("completed", None):
            raise ProviderError("OpenAI returned an incomplete response.")
        return ProviderReply(response.output_text, response.model, getattr(response, "model_version", None))

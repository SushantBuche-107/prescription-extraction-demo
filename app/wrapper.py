import json
from concurrent.futures import Future
from threading import Thread
from time import perf_counter, sleep

from pydantic import ValidationError

from app import gate
from app.config import MAX_ATTEMPTS, TIMEOUT_SECONDS
from app.db import Attempt, Database
from app.intake import Document
from app.prompts import EXTRACTION_PROMPT, retry_prompt
from app.providers.base import AuthenticationError, ConfigurationError, Provider, ProviderError, ProviderReply
from app.schema import Extraction, Medicine, Result


def call_provider(provider: Provider, document: Document, prompt: str) -> ProviderReply:
    reply: Future[ProviderReply] = Future()

    def run():
        try:
            reply.set_result(provider.extract(document, prompt))
        except Exception as error:
            reply.set_exception(error)

    # The SDK also has a transport timeout. A late reply never reaches the gate.
    Thread(target=run, daemon=True).start()
    return reply.result(timeout=TIMEOUT_SECONDS)


def unique_keys(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("Duplicate JSON key")
        result[name] = value
    return result


def invalid_constant(value: str):
    raise ValueError("Non-JSON constant")


def schema_reason(error: ValidationError) -> str:
    issue = error.errors(include_input=False, include_context=False, include_url=False)[0]
    known = Extraction.model_fields.keys() | Medicine.model_fields.keys()
    path = ".".join(str(part) for part in issue["loc"] if isinstance(part, int) or part in known)
    return f"SCHEMA_FAILURE: {issue['type']} at {path or 'root'}"


def extract(document: Document, provider: Provider, db: Database, configured_model: str = "") -> Result:
    simulated = getattr(provider, "simulated", False)
    prompt = EXTRACTION_PROMPT
    reasons: list[str] = []
    last_raw = None

    for number in range(1, MAX_ATTEMPTS + 1):
        started = perf_counter()
        model = getattr(provider, "model", "") or configured_model or "unreported"
        version = None
        payload = None
        current_reasons = []
        outcome = "REJECTED"
        stop = False
        backoff = False
        try:
            reply = call_provider(provider, document, prompt)
        except (AuthenticationError, ConfigurationError) as error:
            current_reasons = [str(error)]
            stop = True
        except TimeoutError:
            current_reasons = ["TIMEOUT: The provider exceeded the attempt deadline."]
        except ProviderError as error:
            current_reasons = [str(error)]
            backoff = error.code == "PROVIDER_ERROR"
        except Exception:
            current_reasons = ["PROVIDER_ERROR: The adapter failed to return a reply."]
            backoff = True
        else:
            model, version = reply.model or model, reply.model_version
            try:
                if not isinstance(reply.raw_text, str):
                    raise ValueError("Expected JSON text")
                last_raw = reply.raw_text
                data = json.loads(last_raw, object_pairs_hook=unique_keys, parse_constant=invalid_constant)
            except (ValueError, RecursionError):
                current_reasons = ["INVALID_JSON: Expected one JSON object with unique keys."]
            else:
                try:
                    extraction = Extraction.model_validate(data)
                    payload, current_reasons = gate.check(document, extraction)
                except ValidationError as error:
                    current_reasons = [schema_reason(error)]
                else:
                    outcome = "ACCEPTED" if payload is not None else "BUSINESS_REJECTED"
                    stop = True

        latency_ms = round((perf_counter() - started) * 1000)
        current_reasons = [db.settings.redact(reason) for reason in current_reasons]
        reasons.extend(current_reasons)
        terminal = stop or number == MAX_ATTEMPTS
        with db.connect() as connection:
            db.record_attempt(connection, document.id, Attempt(
                number, provider.name, model, version, simulated, outcome,
                " | ".join(current_reasons) or None, latency_ms,
            ))
            if terminal:
                gate.resolve(db, connection, document.id, payload, reasons, last_raw)
        if terminal:
            return Result(
                document_id=document.id, status="SAVED" if payload is not None else "NEEDS_REVIEW",
                reasons=[] if payload is not None else reasons, attempt_count=number,
                provider=db.settings.redact(provider.name), simulated=simulated,
            )
        prompt = retry_prompt(" | ".join(current_reasons))
        if backoff:
            sleep(0.1 * number)

import json
from dataclasses import replace

import httpx2
import pytest

from app.config import Settings, load_settings
from app.db import Database
from app.intake import ingest
from app.providers import anthropic, openai
from app.providers.base import ProviderReply
from app.providers.mock import MockProvider
from app.providers.registry import FACTORIES, build_provider
from app.wrapper import extract
from samples.make_samples import CASES, sample_bytes


def test_swap_by_environment_config(monkeypatch, tmp_path):
    class FakeA:
        name = "fake-a"

        def extract(self, document, prompt):
            raw = self.script.extract(document, prompt).raw_text
            return ProviderReply(raw, "fake-a-model", "1")

    class FakeB:
        name = "fake-b"

        def extract(self, document, prompt):
            raw = self.script.extract(document, prompt).raw_text
            return ProviderReply(raw, "fake-b-model", "2")

    monkeypatch.setitem(FACTORIES, "fake-a", lambda settings: FakeA())
    monkeypatch.setitem(FACTORIES, "fake-b", lambda settings: FakeB())
    runs = []
    for name in ("fake-a", "fake-b"):
        monkeypatch.setenv("AI_PROVIDER", name)
        settings = replace(load_settings(), db_path=tmp_path / f"{name}.sqlite3")
        db = Database(settings)
        db.initialize()
        outcomes = []
        for case_id, (_, source_type, _, _) in CASES.items():
            adapter = build_provider(settings)
            adapter.script = MockProvider(case_id)
            filename, data = sample_bytes(case_id)
            result = extract(ingest(case_id, filename, data, source_type), adapter, db)
            outcomes.append((result.status, result.reasons, result.attempt_count))
            assert result.provider == name
            assert db.attempts(case_id)[0]["provider"] == name
        assert len(db.transactions()) == 2
        assert len(db.review()) == 3
        runs.append(outcomes)
    assert runs[0] == runs[1]


@pytest.mark.parametrize("provider_name", ["openai", "anthropic"])
@pytest.mark.parametrize("image_input", [False, True])
def test_real_sdk_request_and_response_mapping(monkeypatch, provider_name, image_input, clean_reply):
    raw = json.dumps(clean_reply)
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        if provider_name == "anthropic":
            body = {
                "id": "msg_test", "type": "message", "role": "assistant", "model": "reported-model",
                "content": [{"type": "text", "text": raw}], "stop_reason": "end_turn",
                "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1},
            }
        else:
            body = {
                "id": "resp_test", "object": "response", "created_at": 1, "status": "completed",
                "model": "reported-model",
                "output": [{"type": "message", "id": "msg_test", "status": "completed",
                            "role": "assistant", "content": [
                                {"type": "output_text", "text": raw, "annotations": []},
                            ]}],
            }
        return httpx2.Response(200, json=body)

    if provider_name == "anthropic":
        sdk, constructor_name = anthropic.anthropic, "Anthropic"
    else:
        sdk, constructor_name = openai.openai, "OpenAI"
    constructor = getattr(sdk, constructor_name)

    def with_transport(**kwargs):
        assert kwargs["max_retries"] == 0
        assert kwargs["timeout"] == 30
        return constructor(**kwargs, http_client=httpx2.Client(transport=httpx2.MockTransport(respond)))

    monkeypatch.setattr(sdk, constructor_name, with_transport)
    settings = Settings(provider=provider_name, model="configured-model",
                        anthropic_api_key="fake-key", openai_api_key="fake-key")
    case = "scan_retry" if image_input else "digital_clean"
    filename, data = sample_bytes(case)
    document = ingest(case, filename, data, CASES[case][1])
    reply = build_provider(settings).extract(document, "extract this")
    assert reply == ProviderReply(raw, "reported-model")
    request, = requests
    assert request["model"] == "configured-model"
    if provider_name == "anthropic":
        assert request["system"] == "extract this"
        content, = request["messages"][0]["content"]
        if image_input:
            assert content["source"]["type"] == "base64"
            assert content["source"]["media_type"] == "image/png"
        else:
            assert content["text"] == document.text
        format_spec = request["output_config"]["format"]
    else:
        assert request["instructions"] == "extract this"
        content, = request["input"][0]["content"]
        if image_input:
            assert content["image_url"].startswith("data:image/png;base64,")
        else:
            assert content["text"] == document.text
        format_spec = request["text"]["format"]
        assert format_spec["strict"] is True
    assert format_spec["type"] == "json_schema"
    assert format_spec["schema"]["additionalProperties"] is False


@pytest.mark.parametrize("name", ["openai", "anthropic"])
def test_missing_api_configuration_is_a_single_review_attempt(name, clean_document, db):
    result = extract(clean_document, build_provider(Settings(provider=name)), db)
    assert result.status == "NEEDS_REVIEW"
    assert result.attempt_count == 1
    assert result.reasons[0].startswith("CONFIGURATION_ERROR: Set AI_MODEL")
    assert db.transactions() == []

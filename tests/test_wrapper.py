import json
from dataclasses import replace
from threading import Event

import pytest

from app import wrapper
from app.prompts import EXTRACTION_PROMPT
from app.providers.base import AuthenticationError, ConfigurationError, ProviderError, ProviderReply, ProviderTimeout


class Scripted:
    name = "test"

    def __init__(self, *replies):
        self.replies = iter(replies)
        self.prompts = []

    def extract(self, document, prompt):
        self.prompts.append(prompt)
        value = next(self.replies)
        if isinstance(value, Exception):
            raise value
        return ProviderReply(value, "fake-model")


def test_retry_uses_last_reason_and_stops_at_three(clean_document, db):
    provider = Scripted("{", '{"extra":1}', "broken")
    result = wrapper.extract(clean_document, provider, db)
    assert [reason.split(":")[0] for reason in result.reasons] == [
        "INVALID_JSON", "SCHEMA_FAILURE", "INVALID_JSON",
    ]
    assert result.status == "NEEDS_REVIEW"
    assert result.attempt_count == len(provider.prompts) == 3
    assert provider.prompts[0] == EXTRACTION_PROMPT
    assert result.reasons[0] in provider.prompts[1]
    assert result.reasons[1] in provider.prompts[2]
    assert result.reasons[0] not in provider.prompts[2]
    assert db.review()[0]["last_raw_output"] == "broken"
    assert [row["attempt_no"] for row in db.attempts(clean_document.id)] == [1, 2, 3]
    assert db.transactions() == []


@pytest.mark.parametrize(("field", "value", "expected"), [
    ("date_as_written", "03/04/26", "AMBIGUOUS_DATE"),
    ("date_as_written", "9999-01-01", "FUTURE_DATE"),
    ("date_as_written", "2025-02-30", "INVALID_DATE"),
    ("patient_name", None, "MISSING_VALUE"),
    ("prescriber_name", "  ", "MISSING_VALUE"),
    ("medicines", [], "MISSING_VALUE"),
    ("unclear_fields", ["patient_name"], "UNCLEAR_FIELDS"),
    ("patient_name", "Different Patient", "NOT_IN_SOURCE"),
    ("dose", None, "MISSING_VALUE"),
    ("name", "Velo", "NOT_IN_SOURCE"),
])
def test_business_rejections_skip_retry(clean_document, clean_reply, db, field, value, expected):
    if field in ("dose", "name"):
        clean_reply["medicines"][0][field] = value
    else:
        clean_reply[field] = value
    result = wrapper.extract(clean_document, Scripted(json.dumps(clean_reply)), db)
    assert result.status == "NEEDS_REVIEW"
    assert result.attempt_count == 1
    assert any(reason.startswith(expected) for reason in result.reasons)
    assert len(db.attempts(clean_document.id)) == 1
    assert db.transactions() == []


@pytest.mark.parametrize("error_type", [AuthenticationError, ConfigurationError])
def test_permanent_errors_skip_retry(clean_document, db, error_type):
    result = wrapper.extract(clean_document, Scripted(error_type("synthetic-test-secret")), db)
    assert result.status == "NEEDS_REVIEW"
    assert result.attempt_count == 1
    assert result.reasons == [f"{error_type.code}: [redacted]"]
    assert db.review()[0]["reasons"] == result.reasons
    assert db.transactions() == []


@pytest.mark.parametrize(("error_type", "backoff"), [(ProviderError, [0.1]), (ProviderTimeout, [])])
def test_transient_errors_retry_and_log(clean_document, clean_reply, db, monkeypatch, error_type, backoff):
    delays = []
    monkeypatch.setattr(wrapper, "sleep", delays.append)
    provider = Scripted(error_type("Temporary failure"), json.dumps(clean_reply))
    result = wrapper.extract(clean_document, provider, db)
    assert result.status == "SAVED"
    assert result.attempt_count == 2
    assert delays == backoff
    first, second = db.attempts(clean_document.id)
    assert first["error_reason"].startswith(error_type.code)
    assert first["error_reason"] in provider.prompts[1]
    assert second["model_version"] == "unreported"


def test_deadline_discards_late_replies(clean_document, clean_reply, db, monkeypatch):
    release = Event()
    monkeypatch.setattr(wrapper, "TIMEOUT_SECONDS", 0.01)

    class SlowProvider:
        name = "slow"

        def extract(self, document, prompt):
            release.wait(1)
            return ProviderReply(json.dumps(clean_reply), "slow-model")

    try:
        result = wrapper.extract(clean_document, SlowProvider(), db)
    finally:
        release.set()
    assert result.attempt_count == 3
    assert all(reason.startswith("TIMEOUT") for reason in result.reasons)
    assert db.transactions() == []


def test_duplicate_json_keys_and_raw_secret_redaction(clean_document, db):
    provider = Scripted(*(['{"patient_name": "a", "patient_name": "synthetic-test-secret"}'] * 3))
    result = wrapper.extract(clean_document, provider, db)
    assert result.status == "NEEDS_REVIEW"
    assert all(reason.startswith("INVALID_JSON") for reason in result.reasons)
    assert "[redacted]" in db.review()[0]["last_raw_output"]
    assert db.transactions() == []


def test_malformed_unicode_is_reviewed_and_audited(clean_document, clean_reply, db):
    clean_reply["patient_name"] = chr(0xD800)
    raw = json.dumps(clean_reply, ensure_ascii=False)
    image_document = replace(clean_document, source_type="photo", text=None, image_bytes=b"fixture")
    result = wrapper.extract(image_document, Scripted(raw, raw, raw), db)
    assert result.status == "NEEDS_REVIEW"
    assert all(reason.startswith("SCHEMA_FAILURE") for reason in result.reasons)
    assert "\\ud800" in db.review()[0]["last_raw_output"]
    assert len(db.attempts(image_document.id)) == 3
    assert db.transactions() == []

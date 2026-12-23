import json

from app.config import ROOT
from app.intake import Document
from app.providers.base import ConfigurationError, ProviderReply


class MockProvider:
    name = "mock"
    model = "SIMULATED scripted replies"
    simulated = True

    def __init__(self, case_id: str | None = None):
        self.case_id = case_id
        self.attempt = 0

    def extract(self, document: Document, prompt: str) -> ProviderReply:
        if self.case_id is None:
            raise ConfigurationError("The simulated provider cannot read real files.")
        scripts = json.loads((ROOT / "samples" / "mock_replies.json").read_text(encoding="utf-8"))
        script = scripts[self.case_id]
        reply = script[self.attempt]
        self.attempt += 1
        raw = reply if isinstance(reply, str) else json.dumps(reply)
        return ProviderReply(raw, self.model, "script-v1")

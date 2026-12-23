import json

import pytest

from app.config import ROOT, Settings
from app.db import Database
from app.intake import ingest
from samples.make_samples import sample_bytes


@pytest.fixture
def db(tmp_path):
    db = Database(Settings(db_path=tmp_path / "test.sqlite3", openai_api_key="synthetic-test-secret"))
    db.initialize()
    return db


@pytest.fixture
def clean_document():
    filename, data = sample_bytes("digital_clean")
    return ingest("test-document", filename, data, "digital")


@pytest.fixture
def clean_reply():
    scripts = json.loads((ROOT / "samples" / "mock_replies.json").read_text(encoding="utf-8"))
    return scripts["digital_clean"][0]

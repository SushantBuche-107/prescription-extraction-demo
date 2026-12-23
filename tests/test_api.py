from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.config import MAX_UPLOAD_BYTES, Settings
from app.intake import ingest
from app.main import create_app
from samples.make_samples import sample_bytes


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(Settings(db_path=tmp_path / "api.sqlite3"))) as session:
        yield session


def test_ui_and_demo_cases(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "Prescription Extraction" in page.text
    assert client.get("/api/config").json() == {"provider": "mock", "simulated": True}
    cases = [
        ("digital_clean", "SAVED", 1, ""),
        ("scan_retry", "SAVED", 2, ""),
        ("photo_ambiguous", "NEEDS_REVIEW", 1, "AMBIGUOUS_DATE"),
        ("handwritten_missing", "NEEDS_REVIEW", 1, "MISSING_VALUE"),
        ("digital_schema_fail", "NEEDS_REVIEW", 3, "SCHEMA_FAILURE"),
    ]
    for case, status, attempts, reason in cases:
        result = client.post("/api/extract", data={"case_id": case}).json()
        assert (result["status"], result["attempt_count"], result["simulated"]) == (status, attempts, True)
        if reason:
            assert result["reasons"][0].startswith(reason)
        timeline = client.get(f"/api/attempts/{result['document_id']}").json()
        assert len(timeline) == attempts
        assert all(row["config_version"] and row["schema_version"] and row["prompt_version"] for row in timeline)
        if case == "scan_retry":
            assert timeline[0]["error_reason"].startswith("INVALID_JSON")
            assert timeline[1]["outcome"] == "ACCEPTED"
    assert len(client.get("/api/transactions").json()) == 2
    assert len(client.get("/api/review").json()) == 3


def test_demo_buttons_ignore_upload_configuration(tmp_path):
    settings = Settings(provider="openai", db_path=tmp_path / "api.sqlite3")
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/config").json() == {"provider": "openai", "simulated": False}
        result = client.post("/api/extract", json={"case_id": "digital_clean"}).json()
        assert result["status"] == "SAVED"
        assert result["simulated"] is True


def test_mock_upload_goes_to_review(client):
    name, data = sample_bytes("digital_clean")
    result = client.post("/api/extract", files={"file": (name, data)}, data={"source_type": "digital"}).json()
    assert result["status"] == "NEEDS_REVIEW"
    assert result["attempt_count"] == 1
    assert "cannot read real files" in result["reasons"][0]
    assert client.get("/api/transactions").json() == []
    assert len(client.get(f"/api/attempts/{result['document_id']}").json()) == 1


@pytest.mark.parametrize(("name", "data", "source", "status", "reason"), [
    ("big.txt", b"a" * (MAX_UPLOAD_BYTES + 1), "digital", 413, "FILE_TOO_LARGE"),
    ("empty.txt", b" ", "digital", 400, "EMPTY_TEXT"),
    ("bad.txt", b"\xff", "digital", 400, "INVALID_TEXT"),
    ("fake.png", b"not an image", "scanned", 400, "INVALID_IMAGE"),
    ("fake.pdf", b"not a PDF", "digital", 400, "INVALID_PDF"),
    ("fake.doc", b"unsupported", "digital", 415, "UNSUPPORTED_FILE_TYPE"),
    ("fake.txt", b"synthetic", "other", 400, "INVALID_SOURCE_TYPE"),
])
def test_intake_errors_are_reviewed_and_audited(client, name, data, source, status, reason):
    response = client.post("/api/extract", files={"file": (name, data)}, data={"source_type": source})
    assert response.status_code == status
    result = response.json()
    assert result["status"] == "NEEDS_REVIEW"
    assert result["attempt_count"] == 0
    assert result["reasons"][0].startswith(reason)
    assert client.get("/api/transactions").json() == []
    assert client.get("/api/review").json()[0]["reasons"] == result["reasons"]
    row, = client.get(f"/api/attempts/{result['document_id']}").json()
    assert (row["attempt_no"], row["outcome"], row["error_reason"]) == (0, "INTAKE_REJECTED", result["reasons"][0])


def test_blank_pdf_asks_for_image(client):
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    buffer = BytesIO()
    writer.write(buffer)
    response = client.post("/api/extract", files={"file": ("scan.pdf", buffer.getvalue())},
                           data={"source_type": "scanned"})
    assert response.status_code == 400
    assert response.json()["reasons"] == ["PDF_NO_TEXT: Upload a PNG or JPEG image of the page."]


def test_pdf_text_is_extracted():
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=100)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
    })
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 10 50 Td (Synthetic prescription) Tj ET")
    page.replace_contents(stream)
    buffer = BytesIO()
    writer.write(buffer)
    assert ingest("pdf", "sample.pdf", buffer.getvalue(), "digital").text.strip() == "Synthetic prescription"


def test_unknown_provider_fails_at_startup(tmp_path):
    with pytest.raises(ValueError, match="Unknown AI_PROVIDER"):
        with TestClient(create_app(Settings(provider="unknown", db_path=tmp_path / "api.sqlite3"))):
            pass


@pytest.mark.parametrize(("data", "code", "reason"), [
    ({"case_id": "invalid"}, 404, "UNKNOWN_DEMO_CASE"),
    ({"something": 1}, 400, "INVALID_REQUEST"),
])
def test_bad_api_request_is_audited(client, data, code, reason):
    response = client.post("/api/extract", json=data)
    assert response.status_code == code
    result = response.json()
    row, = client.get(f"/api/attempts/{result['document_id']}").json()
    assert row["error_reason"].startswith(reason)

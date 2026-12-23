from datetime import date

import pytest
from pydantic import ValidationError

from app import gate
from app.db import save_transaction
from app.schema import Extraction, ValidatedPrescription


def test_gate_builds_validated_record(clean_document, clean_reply):
    payload, reasons = gate.check(clean_document, Extraction.model_validate(clean_reply))
    assert type(payload) is ValidatedPrescription
    assert payload.date_iso == date(2025, 1, 17)
    assert reasons == []


def test_save_rejects_an_extraction_and_plain_dict(db, clean_reply):
    with db.connect() as connection:
        for invalid in (clean_reply, Extraction.model_validate(clean_reply)):
            with pytest.raises(TypeError):
                save_transaction(connection, "invalid", invalid)
    assert db.transactions() == []


def test_save_revalidates_mutated_and_constructed_models(db, clean_document, clean_reply):
    payload, _ = gate.check(clean_document, Extraction.model_validate(clean_reply))
    payload.medicines.clear()
    wrong_date = ValidatedPrescription.model_validate({**clean_reply, "date_iso": date(2025, 1, 18)})
    with db.connect() as connection:
        with pytest.raises(ValidationError):
            save_transaction(connection, "mutated", payload)
        with pytest.raises(ValueError, match="normalized date"):
            save_transaction(connection, "wrong-date", wrong_date)
    assert db.transactions() == []

from datetime import date

import pytest
from pydantic import ValidationError

from app.checks import parse_date
from app.schema import Extraction


def test_strings_and_null_are_accepted(clean_reply):
    clean_reply["medicines"][0]["dose"] = None
    clean_reply["unclear_fields"].append("medicines[0].dose")
    assert Extraction.model_validate(clean_reply).medicines[0].dose is None


@pytest.mark.parametrize("field,value", [("unexpected", "value"), ("patient_name", 1), ("medicines", None)])
def test_rejects_unknown_keys_and_wrong_types(clean_reply, field, value):
    clean_reply[field] = value
    with pytest.raises(ValidationError):
        Extraction.model_validate(clean_reply)


def test_rejects_unknown_nested_keys(clean_reply):
    clean_reply["medicines"][0]["inferred"] = "some value"
    with pytest.raises(ValidationError):
        Extraction.model_validate(clean_reply)


@pytest.mark.parametrize(("written", "expected"), [
    ("03/04/26", (None, "AMBIGUOUS_DATE")),
    ("2025-01-17", (date(2025, 1, 17), None)),
    ("17/01/25", (date(2025, 1, 17), None)),
    ("05/05/25", (date(2025, 5, 5), None)),
    ("17 January 2025", (date(2025, 1, 17), None)),
    ("January 17, 2025", (date(2025, 1, 17), None)),
    ("2025-02-30", (None, "INVALID_DATE")),
    ("9999-01-01", (None, "FUTURE_DATE")),
])
def test_date_parsing(written, expected):
    assert parse_date(written) == expected

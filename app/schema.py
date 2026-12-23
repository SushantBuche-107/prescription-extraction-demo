from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator


class StrictObject(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Medicine(StrictObject):
    name: str | None
    strength: str | None
    dose: str | None
    frequency: str | None
    duration: str | None


class Extraction(StrictObject):
    patient_name: str | None
    prescriber_name: str | None
    date_as_written: str | None
    medicines: list[Medicine]
    unclear_fields: list[str]


WrittenValue = Annotated[str, StringConstraints(pattern=r"\S")]


class ValidatedMedicine(Medicine):
    name: WrittenValue
    strength: WrittenValue
    dose: WrittenValue
    frequency: WrittenValue
    duration: WrittenValue


class ValidatedPrescription(Extraction):
    patient_name: WrittenValue
    prescriber_name: WrittenValue
    date_as_written: WrittenValue
    medicines: Annotated[list[ValidatedMedicine], Field(min_length=1)]
    unclear_fields: Annotated[list[str], Field(max_length=0)]
    date_iso: date

    @field_validator("date_iso")
    @classmethod
    def date_is_not_future(cls, value: date) -> date:
        if value > date.today():
            raise ValueError("the prescription date is in the future")
        return value


class Result(StrictObject):
    document_id: str
    status: Literal["SAVED", "NEEDS_REVIEW"]
    reasons: list[str]
    attempt_count: int
    provider: str
    simulated: bool

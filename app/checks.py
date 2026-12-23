import re
from datetime import date

from app.intake import Document
from app.schema import Extraction, Medicine


MONTHS = ("january february march april may june july august september october "
          "november december").split()
CONTACT_FIELDS = ("patient_name", "prescriber_name", "date_as_written")


def parse_date(value: str) -> tuple[date | None, str | None]:
    def candidate(year: int, month: int, day: int) -> date | None:
        try:
            return date(year, month, day)
        except ValueError:
            return None

    value = value.strip().lower()
    if match := re.fullmatch(r"(\d{4})([-/.])(\d{1,2})\2(\d{1,2})", value):
        year, _, month, day = match.groups()
        parsed = candidate(int(year), int(month), int(day))
    elif match := re.fullmatch(r"(\d{1,2})([-/.])(\d{1,2})\2(\d{2}|\d{4})", value):
        first, _, second, raw_year = match.groups()
        year = int(raw_year) + (2000 if len(raw_year) == 2 else 0)
        candidates = {candidate(year, int(first), int(second)), candidate(year, int(second), int(first))}
        candidates.discard(None)
        if len(candidates) > 1:
            return None, "AMBIGUOUS_DATE"
        parsed = candidates.pop() if candidates else None
    else:
        month_first = re.fullmatch(r"([a-z]+)\s+(\d{1,2}),?\s+(\d{4})", value)
        day_first = re.fullmatch(r"(\d{1,2})\s+([a-z]+)\s+(\d{4})", value)
        if not (month_first or day_first):
            return None, "INVALID_DATE"
        if month_first:
            month_name, day, year = month_first.groups()
        else:
            day, month_name, year = day_first.groups()
        month = next((i for i, name in enumerate(MONTHS, 1) if month_name in (name, name[:3])), 0)
        parsed = candidate(int(year), month, int(day))
    if parsed is None:
        return None, "INVALID_DATE"
    if parsed > date.today():
        return None, "FUTURE_DATE"
    return parsed, None


def business_checks(document: Document, extraction: Extraction) -> tuple[date | None, list[str]]:
    fields = [(name, getattr(extraction, name)) for name in CONTACT_FIELDS]
    fields.extend(
        (f"medicines[{index}].{name}", getattr(medicine, name))
        for index, medicine in enumerate(extraction.medicines)
        for name in Medicine.model_fields
    )
    reasons = [f"MISSING_VALUE: {field}" for field, value in fields if not (value and value.strip())]
    if not extraction.medicines:
        reasons.append("MISSING_VALUE: medicines")
    if extraction.unclear_fields:
        reasons.append("UNCLEAR_FIELDS: The provider marked fields as unclear.")

    normalized_date = None
    if extraction.date_as_written and extraction.date_as_written.strip():
        normalized_date, error = parse_date(extraction.date_as_written)
        if error:
            reasons.append(f"{error}: date_as_written")

    if document.text is not None:
        source = " ".join(document.text.split())
        for field, value in fields:
            if not value or not (written := " ".join(value.split())):
                continue
            start = r"(?<!\w)" if written[0].isalnum() else ""
            end = r"(?!\w)" if written[-1].isalnum() else ""
            if not re.search(start + re.escape(written) + end, source):
                reasons.append(f"NOT_IN_SOURCE: {field}")
    return normalized_date, reasons

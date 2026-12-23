import sqlite3

from app.checks import business_checks
from app.db import Database, save_transaction
from app.intake import Document
from app.schema import Extraction, ValidatedPrescription


def check(document: Document, extraction: Extraction) -> tuple[ValidatedPrescription | None, list[str]]:
    normalized_date, reasons = business_checks(document, extraction)
    if reasons:
        return None, reasons
    return ValidatedPrescription.model_validate({
        **extraction.model_dump(),
        "date_iso": normalized_date,
    }), []


def resolve(db: Database, connection: sqlite3.Connection, document_id: str,
            payload: ValidatedPrescription | None, reasons: list[str], raw: str | None):
    if payload is None:
        db.queue_review(connection, document_id, reasons, raw)
    else:
        save_transaction(connection, document_id, payload)

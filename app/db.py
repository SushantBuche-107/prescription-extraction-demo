import json
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass

from app.checks import parse_date
from app.config import CONFIG_VERSION, PROMPT_VERSION, SCHEMA_VERSION, Settings
from app.schema import ValidatedPrescription


TIMESTAMP = "TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))"


@dataclass(frozen=True)
class Attempt:
    attempt_no: int
    provider: str
    model: str
    model_version: str | None
    simulated: bool
    outcome: str
    error_reason: str | None
    latency_ms: int


class Database:
    def __init__(self, settings: Settings):
        self.settings = settings

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.settings.db_path)) as connection, connection:
            connection.row_factory = sqlite3.Row
            yield connection

    def initialize(self):
        self.settings.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            connection.executescript(f"""
                CREATE TABLE IF NOT EXISTS transactions (
                    id INTEGER PRIMARY KEY, document_id TEXT NOT NULL UNIQUE,
                    payload_json TEXT NOT NULL, created_at {TIMESTAMP}
                );
                CREATE TABLE IF NOT EXISTS review_queue (
                    id INTEGER PRIMARY KEY, document_id TEXT NOT NULL,
                    reasons_json TEXT NOT NULL, last_raw_output TEXT, created_at {TIMESTAMP}
                );
                CREATE TABLE IF NOT EXISTS attempts (
                    id INTEGER PRIMARY KEY, document_id TEXT NOT NULL, attempt_no INTEGER NOT NULL,
                    provider TEXT NOT NULL, model TEXT NOT NULL, model_version TEXT NOT NULL,
                    config_version TEXT NOT NULL, prompt_version TEXT NOT NULL, schema_version TEXT NOT NULL,
                    simulated INTEGER NOT NULL, outcome TEXT NOT NULL, error_reason TEXT,
                    latency_ms INTEGER NOT NULL, created_at {TIMESTAMP},
                    UNIQUE (document_id, attempt_no)
                );
            """)

    def record_attempt(self, connection: sqlite3.Connection, document_id: str, attempt: Attempt):
        redact = self.settings.redact
        connection.execute(
            """INSERT INTO attempts (document_id, attempt_no, provider, model, model_version,
               config_version, prompt_version, schema_version, simulated, outcome, error_reason,
               latency_ms) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (document_id, attempt.attempt_no, redact(attempt.provider), redact(attempt.model),
             redact(attempt.model_version) or "unreported", CONFIG_VERSION, PROMPT_VERSION,
             SCHEMA_VERSION, attempt.simulated, attempt.outcome, redact(attempt.error_reason),
             attempt.latency_ms),
        )

    def queue_review(self, connection: sqlite3.Connection, document_id: str, reasons: list[str],
                     last_raw_output: str | None):
        raw = self.settings.redact(last_raw_output)
        if raw is not None:
            raw = raw.encode("utf-8", errors="backslashreplace").decode("utf-8")
        connection.execute(
            "INSERT INTO review_queue (document_id, reasons_json, last_raw_output) VALUES (?, ?, ?)",
            (document_id, json.dumps([self.settings.redact(reason) for reason in reasons]), raw),
        )

    def transactions(self) -> list[dict]:
        with self.connect() as connection:
            rows = connection.execute("SELECT * FROM transactions ORDER BY id DESC").fetchall()
        records = [dict(row) for row in rows]
        for record in records:
            record["payload"] = json.loads(record.pop("payload_json"))
        return records

    def review(self) -> list[dict]:
        with self.connect() as connection:
            rows = connection.execute("SELECT * FROM review_queue ORDER BY id DESC").fetchall()
        records = [dict(row) for row in rows]
        for record in records:
            record["reasons"] = json.loads(record.pop("reasons_json"))
        return records

    def attempts(self, document_id: str) -> list[dict]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM attempts WHERE document_id = ? ORDER BY attempt_no", (document_id,)
            ).fetchall()
        return [dict(row, simulated=bool(row["simulated"])) for row in rows]


def save_transaction(connection: sqlite3.Connection, document_id: str, payload: ValidatedPrescription):
    if type(payload) is not ValidatedPrescription:
        raise TypeError("save_transaction requires a ValidatedPrescription")
    checked = ValidatedPrescription.model_validate(payload.model_dump())
    parsed, error = parse_date(checked.date_as_written)
    if error or parsed != checked.date_iso:
        raise ValueError("The normalized date must match the unambiguous written date")
    connection.execute(
        "INSERT INTO transactions (document_id, payload_json) VALUES (?, ?)",
        (document_id, checked.model_dump_json()),
    )

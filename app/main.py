import json
import sqlite3
from contextlib import asynccontextmanager
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import gate, wrapper
from app.config import MAX_UPLOAD_BYTES, ROOT, Settings, load_settings
from app.db import Attempt, Database
from app.intake import SOURCE_TYPES, IntakeError, ingest
from app.providers.mock import MockProvider
from app.providers.registry import build_provider
from app.schema import Result
from samples.make_samples import CASES, sample_bytes


async def extraction_input(request: Request) -> tuple[str, str, bytes, str]:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].lower()
    if content_type == "application/json":
        try:
            data = await request.json()
        except (ValueError, RecursionError):
            data = None
        if not isinstance(data, dict) or set(data) != {"case_id"} or not isinstance(data["case_id"], str):
            raise IntakeError("INVALID_REQUEST: Send a demo case ID or a file with its source type.")
        return data["case_id"], "", b"", ""
    if content_type not in ("multipart/form-data", "application/x-www-form-urlencoded"):
        raise IntakeError("INVALID_REQUEST: Send a demo case ID or a file with its source type.")
    try:
        async with request.form(max_files=1, max_fields=4) as form:
            case_id = form.get("case_id")
            file = form.get("file")
            source_type = form.get("source_type")
            if isinstance(case_id, str) and case_id and file is None:
                return case_id, "", b"", ""
            if case_id is not None or not isinstance(file, UploadFile) or not file.filename:
                raise IntakeError("INVALID_REQUEST: Provide either a demo case ID or one upload.")
            if source_type not in SOURCE_TYPES:
                raise IntakeError("INVALID_SOURCE_TYPE: Choose Digital, Scanned, Photo, or Handwritten.")
            return "", file.filename, await file.read(MAX_UPLOAD_BYTES + 1), source_type
    except (StarletteHTTPException, ValueError):
        raise IntakeError("INVALID_REQUEST: The upload form could not be parsed.") from None


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(api: FastAPI):
        active = settings or load_settings()
        api.state.provider = build_provider(active)
        api.state.db = Database(active)
        api.state.db.initialize()
        yield

    api = FastAPI(title="Prescription Extraction", lifespan=lifespan)

    @api.exception_handler(sqlite3.Error)
    async def database_error(request: Request, error: sqlite3.Error):
        return JSONResponse(
            status_code=503, content={"detail": "DATABASE_ERROR: SQLite could not complete the request."},
        )

    @api.get("/", include_in_schema=False)
    def home():
        return FileResponse(ROOT / "app" / "static" / "index.html")

    @api.get("/api/config")
    def public_config():
        return {
            "provider": api.state.provider.name,
            "simulated": getattr(api.state.provider, "simulated", False),
        }

    @api.post("/api/extract", response_model=Result)
    async def extract(request: Request):
        document_id = str(uuid4())
        started = perf_counter()
        db = api.state.db
        provider = api.state.provider

        def process(case_id: str, filename: str, data: bytes, source_type: str):
            nonlocal provider
            if case_id or not filename:
                provider = MockProvider(case_id)
                if case_id not in CASES:
                    raise IntakeError("UNKNOWN_DEMO_CASE: Choose one of the five demo cases.", 404)
                filename, data = sample_bytes(case_id)
                source_type = CASES[case_id][1]
            document = ingest(document_id, filename, data, source_type)
            return wrapper.extract(document, provider, db, db.settings.model)

        def reject(error: IntakeError):
            reason = str(error)
            simulated = getattr(provider, "simulated", False)
            with db.connect() as connection:
                db.record_attempt(connection, document_id, Attempt(
                    0, provider.name, getattr(provider, "model", "") or db.settings.model or "unreported",
                    None, simulated, "INTAKE_REJECTED", reason, round((perf_counter() - started) * 1000),
                ))
                gate.resolve(db, connection, document_id, None, [reason], None)
            result = Result(document_id=document_id, status="NEEDS_REVIEW", reasons=[reason],
                            attempt_count=0, provider=provider.name, simulated=simulated)
            return JSONResponse(status_code=error.status_code, content=result.model_dump())

        try:
            inputs = await extraction_input(request)
            return await run_in_threadpool(process, *inputs)
        except IntakeError as error:
            return await run_in_threadpool(reject, error)

    @api.get("/api/transactions")
    def transactions():
        return api.state.db.transactions()

    @api.get("/api/review")
    def review():
        return api.state.db.review()

    @api.get("/api/attempts/{document_id}")
    def attempts(document_id: str):
        return api.state.db.attempts(document_id)

    return api


app = create_app()

# Prescription Extraction Demo

A local FastAPI application that turns synthetic prescription documents into structured records. It checks the provider response before saving anything, sends incomplete or ambiguous results to review, and records each extraction attempt in SQLite.

The built-in mock runs five repeatable cases without credentials. OpenAI and Anthropic adapters support live text and image uploads. Use synthetic inputs only. This prototype is for demonstration and has no clinical validation.

## Demo

### Simulated demo

A scanned case retries after invalid JSON, then saves. An ambiguous date goes straight to review.

https://github.com/user-attachments/assets/2e77a6ff-e7ad-4d48-bf50-6b37a86ce33a

[Download the simulated demo MP4 · 14 s](demo/simulated-demo.mp4)

![Simulated scan showing the failed attempt, accepted retry, and saved record](demo/01-simulated-retry.jpg)

### Real-model demo

A synthetic digital upload saves. A watermarked prescription photo goes to review.

https://github.com/user-attachments/assets/ef2e47b3-3674-4df4-8afc-6ab706172ebb

[Download the real-model demo MP4 · 19 s](demo/real-provider-demo.mp4)

![Real digital upload saved on the first attempt](demo/02-real-digital.jpg)

![Real prescription photo routed to review after two timeouts and a business-rule rejection](demo/03-real-photo.jpg)

[Smoke-test audit JSON](demo/smoke-audit.json)

The recorded smoke test used Qwen3-VL-2B through llama.cpp and a temporary local test adapter. The digital file saved on its first attempt in 13.5 seconds. The photo timed out twice and returned on attempt three in 16.9 seconds. It went to review with missing prescriber information and unclear fields. The model also put the photo's quantity in the duration field. The run produced one saved record, one review entry, and four audit rows.

## How it works

```mermaid
flowchart LR
    A[File or sample] --> B[Intake]
    B --> C[Provider adapter]
    C --> D[Normalize and validate]
    D -->|Pass| E[SQLite transaction]
    D -->|Missing, ambiguous, or retries exhausted| F[Review queue]
    B -->|Intake rejected| F
    C --> G[Attempt audit]
```

Intake reads UTF-8 text and PDF text layers, or forwards validated images to the selected provider. The wrapper validates the structured reply, checks that required fields are present, resolves dates only when unambiguous, and checks that extracted values occur in digital source text. Only the final gate writes a validated prescription to the transaction table.

## Setup and run

Use Python 3.11 or later. Run the commands from `rx-extract`. On Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

On macOS or Linux:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open [the demo](http://127.0.0.1:8000). The default provider is `mock` and needs no credentials. SQLite creates `rx-extract.sqlite3` on startup. Set `RX_DB_PATH` in the environment or `.env` to use another file.

## Three-minute demo

1. Run **Clean prescription** and **Broken JSON, then valid**. Both save. The scanned case shows an invalid JSON rejection followed by acceptance.
2. Run **Ambiguous date** and **Missing dose**. Each goes to review after one attempt. Look for `AMBIGUOUS_DATE` and `MISSING_VALUE`.
3. Run **Three schema failures**. The audit trail shows three rejections. The saved record count stays at two on a fresh database.
4. Upload `samples/digital_clean.txt` with **Digital** selected. The upload goes to review with a message that the mock cannot read uploaded files. Expand **Last provider output** on a schema rejection or use **View audit trail** to inspect an earlier run.

Run `python samples/make_samples.py` with the project interpreter to regenerate the five synthetic documents. The demo uses these same fixtures in memory.

## Upload provider

Set `AI_PROVIDER=openai` or `AI_PROVIDER=anthropic` in `.env`. Set `AI_MODEL` to a model you can access that supports image input and structured output, and set its corresponding API key. Restart the server. Environment variables take precedence over `.env`. Demo buttons still use scripted replies.

Missing credentials or a missing model produce a single audited configuration rejection on upload. An unknown provider name fails startup. SDK retries are disabled so each wrapper attempt makes at most one provider request. The wrapper uses a 30-second deadline per attempt, and SQLite records each outcome. The SDKs expose the reported model ID, which may itself be a snapshot ID. A separate model version is recorded as `unreported` when absent.

The adapters use OpenAI Responses and Anthropic Messages. See the official references for [OpenAI image inputs](https://developers.openai.com/api/docs/guides/images-vision?api-mode=responses), [OpenAI structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs), [Anthropic Messages](https://platform.claude.com/docs/en/api/python/messages), and [Anthropic structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs/raw-json-schema).

## Test

Run `python -m pytest tests -q` with the project interpreter. Tests cover intake, validation, retries, saving and review, switching adapters, and the API. The suite uses temporary SQLite databases and stubbed SDK responses, so it runs offline without API keys.

## API

- `POST /api/extract` accepts multipart fields `file` and `source_type`, or a `case_id` in form or JSON data. Intake errors include the review result and document ID in the response. Intake entries use attempt number zero.
- `GET /api/transactions` and `GET /api/review` list saved records and review entries.
- `GET /api/attempts/{document_id}` shows the audit trail. `GET /api/config` reports the active upload provider.

## Limits

- The app accepts UTF-8 TXT, text-layer PDF, PNG, and JPEG uploads up to 5 MB. Images have a 20-megapixel cap. Convert an image-only PDF page to PNG or JPEG first.
- Date parsing supports year-first numeric dates, day-first or month-first numeric dates, and English month names. Two-digit years use 2000–2099. Dates with two distinct valid month/day readings always go to review.
- Source matching checks literal values in digital text after whitespace normalization. Image cases have no independent transcription check. The handwritten fixture is a generated approximation. The mock measures the extraction workflow and gate using scripted replies.
- SQLite retains extracted values and the last provider reply for review. The prototype has no authentication, automatic retention policy, or clinical verification. SQLite outages surface as request errors and prevent audit writes while the database is unavailable.

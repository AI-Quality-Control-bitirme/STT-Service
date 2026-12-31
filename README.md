# STT-Service

Speech-to-text conversion service for the AI Quality Control platform.

## Project structure

```
STT-Service/
├── alembic/                 # Database migrations
│   └── versions/
├── app/
│   ├── main.py              # FastAPI application entry point
│   ├── api/
│   │   ├── admin_auth.py    # X-Admin-Api-Key check (SCRUM-104)
│   │   ├── deps.py
│   │   └── routes/
│   │       ├── health.py
│   │       ├── calls.py
│   │       └── transcribe.py  # Upload + STT (SCRUM-56)
│   ├── services/
│   │   └── stt/             # local faster-whisper, OpenAI Whisper, ElevenLabs Scribe, mock (tests)
│   ├── core/
│   │   ├── config.py
│   │   ├── logging.py
│   │   └── request_context.py  # correlation ID of the current request
│   ├── db/
│   │   ├── base.py
│   │   └── session.py
│   ├── models/              # SQLAlchemy models (calls, transcriptions)
│   ├── repositories/
│   └── schemas/             # Pydantic request/response models
├── docs/
├── tests/
├── .env.example
├── alembic.ini
├── requirements.txt
└── README.md
```

## Prerequisites

- Python 3.11+
- PostgreSQL 14+
- **ffmpeg** (recommended for decoding non-WAV uploads; `faster-whisper` uses PyAV)

## Setup

1. Create and activate a virtual environment:

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

2. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

   The first local transcription downloads the Whisper weights from Hugging Face
   (default model size `tiny`, ~75 MB). No API key is required.

3. Copy environment configuration:

   ```bash
   cp .env.example .env
   ```

   | Variable                   | Default                                                          | Description                        |
   |----------------------------|--------------------------------------------------------------------|------------------------------------|
   | `APP_NAME`                 | STT Service                                                        | Application display name           |
   | `APP_ENV`                  | development                                                        | Environment label                  |
   | `DEBUG`                    | true                                                               | Enable debug mode                  |
   | `DATABASE_URL`             | postgresql+psycopg://stt_user:stt_pass@localhost:5432/stt_db     | PostgreSQL connection              |
   | `STT_PROVIDER`             | local                                                              | `local`, `openai`, `scribe`, or `mock` |
   | `LOCAL_WHISPER_MODEL`      | tiny                                                               | faster-whisper size: tiny/base/...  |
   | `LOCAL_WHISPER_DEVICE`     | cpu                                                                | `cpu` or `cuda`                    |
   | `LOCAL_WHISPER_COMPUTE_TYPE` | int8                                                             | int8 / float16 / ...               |
   | `OPENAI_API_KEY`           | (unset)                                                            | Required when `STT_PROVIDER=openai`|
   | `OPENAI_WHISPER_MODEL`     | whisper-1                                                          | Model used when `STT_PROVIDER=openai` |
   | `ELEVENLABS_API_KEY`       | (unset)                                                            | Required when `STT_PROVIDER=scribe` |
   | `SCRIBE_MODEL`             | scribe_v3                                                          | `scribe_v3` or `scribe_v2`         |
   | `SCRIBE_ZERO_RETENTION`    | false                                                              | Zero retention, for ElevenLabs enterprise accounts |
   | `UPLOAD_DIR`               | uploads                                                            | Stored audio files                 |
   | `MAX_UPLOAD_SIZE_MB`       | 25                                                                 | Upload size limit                  |
   | `AUTO_TRANSCRIBE_UPLOADS`  | true                                                               | Transcribe `POST /calls` uploads in the background |
   | `ADMIN_API_KEY`            | (dev default in `.env.example`)                                    | Shared secret; Admin sends `X-Admin-Api-Key` (SCRUM-104) |

   The app does not read the host and the port from the environment. Set them on the `uvicorn` command.

4. Create the database (once) and run migrations:

   ```bash
   alembic upgrade head
   ```

## Database schema

**`calls`** — call metadata and audio reference

| Column               | Type        | Notes                              |
|----------------------|-------------|------------------------------------|
| `id`                 | UUID (PK)   |                                    |
| `correlation_id`     | UUID        | Optional. Null on legacy calls. See [docs/correlation-id.md](docs/correlation-id.md) |
| `external_call_id`   | string      | Optional external reference        |
| `caller_number`      | string      |                                    |
| `callee_number`      | string      |                                    |
| `audio_file_ref`     | text        | Path or URI to audio file          |
| `processing_status`  | enum        | `PENDING` / `PROCESSING` / `COMPLETED` / `FAILED`. The API returns lower case |
| `call_started_at`    | timestamptz |                                    |
| `call_ended_at`      | timestamptz |                                    |
| `duration_seconds`   | integer     |                                    |
| `created_at`         | timestamptz |                                    |
| `updated_at`         | timestamptz |                                    |

**`transcriptions`** — transcription results linked to a call

| Column               | Type        | Notes                              |
|----------------------|-------------|------------------------------------|
| `id`                 | UUID (PK)   |                                    |
| `call_id`            | UUID (FK)   | References `calls.id`              |
| `transcript_text`    | text        |                                    |
| `segments`           | JSON        | Speaker turns with role and times (`scribe` only). Null on older rows and with the other providers |
| `language`           | string      |                                    |
| `processing_status`  | enum        | `PENDING` / `PROCESSING` / `COMPLETED` / `FAILED`. The API returns lower case |
| `error_message`      | text        | Set when status is failed          |
| `created_at`         | timestamptz |                                    |
| `updated_at`         | timestamptz |                                    |

Only `STT_PROVIDER=scribe` stores speaker roles and timestamps (see [Speaker roles and timestamps](#speaker-roles-and-timestamps-scrum-79)). The `local`, `openai` and `mock` providers return plain text and an empty segment list.

## Startup

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

API docs: `http://localhost:8000/docs`

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

Tests use an in-memory SQLite database and do not need PostgreSQL or Whisper weights.

## Health check

```bash
curl -i http://localhost:8000/health
```

`GET /health` is public (Compose health checks). All `/calls`, `/transcriptions`, and `/transcribe` routes require the Admin shared secret in header `X-Admin-Api-Key`, matching `ADMIN_API_KEY`. Without it they answer `401`.

The examples below read the key from your `.env`:

```bash
export ADMIN_API_KEY=$(grep '^ADMIN_API_KEY=' .env | cut -d= -f2-)
```

## Audio upload (SCRUM-55)

`POST /calls` accepts an MP3 or WAV call recording and optional call metadata as `multipart/form-data`. The service stores the audio in `UPLOAD_DIR` as `<call_id>.mp3` or `<call_id>.wav` and records the call with `processing_status=pending`.

After the `201` response is sent, the configured STT provider transcribes the call in the background (SCRUM-81): the call moves to `processing`, then to `completed` or `failed`. Poll `GET /calls/{id}` to follow it. Set `AUTO_TRANSCRIBE_UPLOADS=false` to keep uploaded calls `pending`.

```bash
curl -s -X POST http://localhost:8000/calls \
  -H "X-Admin-Api-Key: ${ADMIN_API_KEY}" \
  -F "audio=@/path/to/call-001.mp3;type=audio/mpeg" \
  -F "caller_number=+905551234567" \
  -F "callee_number=+902321234567" \
  -F "external_call_id=pbx-42" \
  -F "call_started_at=2026-11-20T10:00:00Z" \
  -F "call_ended_at=2026-11-20T10:05:00Z" \
  -F "duration_seconds=300" | python3 -m json.tool
```

| Field | Required | Validation |
|-------|----------|------------|
| `audio` | yes | Nonempty MP3 or RIFF/WAVE file. Use the corresponding extension and media type (`audio/mpeg` or `audio/wav`). Size limit is `MAX_UPLOAD_SIZE_MB`. |
| `external_call_id` | no | max 255 characters |
| `caller_number`, `callee_number` | no | max 64 characters |
| `call_started_at`, `call_ended_at` | no | ISO 8601; end must not be before start |
| `duration_seconds` | no | integer ≥ 0 |

Error responses:

| Status | When |
|--------|------|
| `415` | Unsupported extension or content type, or invalid audio header |
| `413` | File larger than `MAX_UPLOAD_SIZE_MB` |
| `422` | Missing or empty file, invalid metadata, or a `correlation_id` that is not a UUID or disagrees with the header |

## Status and transcript retrieval (SCRUM-57)

Used by Admin-Backend to poll a call and fetch its transcript. Admin-Backend sends the transcript to the AI Evaluation Service.

```bash
# processing_status: pending / processing / completed / failed
curl -s -H "X-Admin-Api-Key: ${ADMIN_API_KEY}" "http://localhost:8000/calls/${CALL_ID}"
# latest completed transcript
curl -s -H "X-Admin-Api-Key: ${ADMIN_API_KEY}" "http://localhost:8000/calls/${CALL_ID}/transcript"
```

`GET /calls/{id}/transcript` returns `call_id`, `correlation_id`, `transcription_id`, `transcript_text`, `segments`, `language`, `created_at` and `updated_at` when the latest transcription is completed. `correlation_id` is null when the upload did not send one.

| Status | When |
|--------|------|
| `200` | Latest transcription is completed |
| `404` | Unknown call, or call is completed but has no transcript text |
| `409` | Transcription is `pending`, `processing` or `failed`; `detail` contains `message`, `call_id`, `correlation_id`, `processing_status` and `error_message` |
| `422` | Call ID is not a valid UUID |

Example `409` body:

```json
{
  "detail": {
    "message": "Transcription is not ready yet",
    "call_id": "6f1c...",
    "correlation_id": "b7e2...",
    "processing_status": "processing",
    "error_message": null
  }
}
```

## Speaker roles and timestamps (SCRUM-79)

For diarized calls, set `STT_PROVIDER=scribe` and configure `ELEVENLABS_API_KEY`
on the STT server. Scribe v3 processes the recording on ElevenLabs and detects the
speaker count automatically. This helps distinguish a recorded greeting from the two
people on a call. The role labels still need review when an automated greeting is present.
Set `SCRIBE_MODEL=scribe_v2` to select the previous model with its two-speaker limit. Enable
this provider only for recordings approved for external processing. Enterprise
accounts can opt into zero retention with `SCRIBE_ZERO_RETENTION=true`.
Run `alembic upgrade head` before starting the updated service.

`GET /calls/{id}/transcript` returns the original text plus ordered `segments`.
Each segment includes a stable `segment_id`, `text`, `start_ms`, `end_ms`, and
a speaker role. Adjacent words from the same speaker are grouped. Scribe's
`agent` maps to `representative`; `customer` stays `customer`. The API also
returns `start` and `end` in seconds for the AIP input schema. Existing
text-only transcripts and providers return an empty segment list.

For a manual check, upload an approved two-person Turkish recording and poll
the transcript. Check both roles and the timing against the audio, fetch again
to check IDs, and record any mislabels in the PR. Provider errors leave the
call failed with an error summary.

## Calls and transcriptions (SCRUM-54)

Add a transcription result:

```bash
CALL_ID=<uuid-from-create-response>
curl -s -X POST "http://localhost:8000/calls/${CALL_ID}/transcriptions" \
  -H "X-Admin-Api-Key: ${ADMIN_API_KEY}" \
  -H 'Content-Type: application/json' \
  -d '{"transcript_text": "Merhaba, buyurun.", "language": "tr"}'
```

Retrieve call with nested transcriptions:

```bash
curl -s -H "X-Admin-Api-Key: ${ADMIN_API_KEY}" "http://localhost:8000/calls/${CALL_ID}"
```

Retrieve a transcription by id:

```bash
curl -s -H "X-Admin-Api-Key: ${ADMIN_API_KEY}" "http://localhost:8000/transcriptions/<transcription-uuid>"
```

## Speech-to-text (SCRUM-56)

`POST /transcribe` accepts a multipart audio upload, runs the configured STT provider, and persists the call + transcription rows (including `processing_status`).

### Providers

| `STT_PROVIDER` | Behavior |
|----------------|----------|
| `local` (default) | **faster-whisper** on CPU; no API key. Default model `tiny` (fast demo). First request downloads model weights. |
| `openai` | OpenAI Whisper API (`OPENAI_API_KEY` required). Optional upgrade for better accuracy. |
| `scribe` | ElevenLabs Scribe (`ELEVENLABS_API_KEY` required, paid). The only provider that returns speaker roles and timestamps. |
| `mock` | Placeholder transcript only. Set explicitly for automated tests/CI — **not** used by default. |

### Verify local transcription (default)

Use any speech recording (WAV, MP3, or FLAC). Example with OpenAI's public JFK test clip:

```bash
curl -L -o /tmp/sample_speech.flac \
  "https://raw.githubusercontent.com/openai/whisper/main/tests/jfk.flac"

# STT_PROVIDER defaults to local; PostgreSQL must be running and migrated
uvicorn app.main:app --host 0.0.0.0 --port 8000

curl -s -X POST http://localhost:8000/transcribe \
  -H "X-Admin-Api-Key: ${ADMIN_API_KEY}" \
  -F "audio=@/tmp/sample_speech.flac;type=audio/flac" \
  -F "caller_number=+905551234567" | python3 -m json.tool
```

Expect:

- `transcription.processing_status` → `completed`
- `transcription.transcript_text` → real words (not a `[mock]` prefix)
- `transcription.language` → detected language when confidence is high enough

For a quick unit smoke test without HTTP or PostgreSQL:

```bash
python3 - <<'PY'
from pathlib import Path
from app.services.stt.factory import get_stt_provider
from app.core.config import Settings

provider = get_stt_provider(Settings(stt_provider="local", local_whisper_model="tiny"))
# replace with any local speech .wav path
result = provider.transcribe(Path("/tmp/sample_speech.flac"))
print(result.text)
PY
```

### Mock provider (tests only)

```bash
export STT_PROVIDER=mock
uvicorn app.main:app --host 0.0.0.0 --port 8000

curl -s -X POST http://localhost:8000/transcribe \
  -H "X-Admin-Api-Key: ${ADMIN_API_KEY}" \
  -F "audio=@/tmp/sample_speech.flac;type=audio/flac" | python3 -m json.tool
```

Expect a `[mock]` transcript string.

### OpenAI Whisper (optional cloud)

```bash
export STT_PROVIDER=openai
export OPENAI_API_KEY=sk-your-key
uvicorn app.main:app --host 0.0.0.0 --port 8000

curl -s -X POST http://localhost:8000/transcribe \
  -H "X-Admin-Api-Key: ${ADMIN_API_KEY}" \
  -F "audio=@/path/to/recording.mp3;type=audio/mpeg" \
  -F "external_call_id=demo-001" | python3 -m json.tool
```

### Provider failure handling

Failures are logged server-side (`STT provider failed for call ...`) and stored on the transcription row:

- `transcription.processing_status` → `failed`
- `transcription.error_message` → provider error text
- `call.processing_status` → `failed`

To verify OpenAI wiring without a key:

```bash
STT_PROVIDER=openai uvicorn app.main:app --port 8000
```

The service starts. `POST /transcribe` answers `201` with `transcription.processing_status` `failed` and the error message `OPENAI_API_KEY is required when STT_PROVIDER=openai`.

### Manual transcription quality testing

1. Prepare 2–3 reference recordings (e.g. clear Turkish support call, noisy line, short greeting) with known expected phrases.
2. Run each file through `POST /transcribe` with default `STT_PROVIDER=local` or with `openai` and a valid `OPENAI_API_KEY`.
3. Compare `transcription.transcript_text` to the expected text:
   - Note word errors, missing sentences, and language detection (`language` field when available).
4. Re-fetch via `GET /transcriptions/{id}` or `GET /calls/{call_id}` to confirm persistence.
5. Record findings (file name, expected vs actual, pass/fail) in your sprint notes or Jira comment for SCRUM-56.

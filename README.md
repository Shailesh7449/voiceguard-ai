# VoiceGuard AI

**AI Voice Agent Safety & Invariant Verification Platform** (Yubi Engineering Campus Challenge — Problem 4).

VoiceGuard AI ingests voice call recordings (`.wav`, `.mp3`) and transcripts, transcribes audio with **Faster-Whisper**, performs prompt-injection-guarded semantic safety analysis with **Google Gemini (`google-genai`)**, independently enforces **7 deterministic safety invariants (`INV-001`–`INV-007`)**, computes explainable mathematical risk scores, triggers mandatory escalations for critical breaches, and exposes live compliance operations in a **React + TypeScript** dashboard.

---

## Architecture

```mermaid
flowchart LR
  UI["React + Vite + TS Dashboard"] -->|REST + X-API-Key| API["FastAPI Gateway & RBAC"]
  API --> ING["Call Ingestion & Streaming Storage"]
  ING -->|Audio on Disk| DISK[("Audio Filesystem")]
  ING --> DB[("SQLite WAL / PostgreSQL")]
  API --> POOL["Bounded Async Worker Pool"]
  POOL --> WHISPER["Faster-Whisper (WAV/MP3 -> Segments)"]
  POOL --> GEMINI["Gemini Safety Auditor (google-genai)"]
  WHISPER --> INV["Deterministic Invariant Engine (INV-001..INV-007)"]
  GEMINI --> INV
  INV --> RISK["Mathematical Risk Engine (0-100 + Critical Override)"]
  RISK --> DB
```

---

## Technology Stack

- **Backend:** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 (SQLite WAL dev / PostgreSQL `psycopg` prod), `google-genai`, `faster-whisper` (`ctranslate2`, `av`), `uv`
- **Frontend:** React 19, Vite 6, TypeScript, Tailwind CSS v4, Recharts, Lucide Icons
- **Testing & Benchmarking:** `pytest`, `pytest-asyncio`, `hypothesis`, `locust`, `httpx`
- **Containerization:** Docker, Docker Compose (`postgres:16-alpine`, `backend`, `frontend` Nginx), `Makefile`

---

## Setup & Environment Variables

1. Copy `.env.example` to `.env` and set your local secrets (never commit `.env`):
   - `GEMINI_API_KEY`: Google Gemini API key (if unset, deterministic checks remain operational and AI status reports `UNAVAILABLE`)
   - `GEMINI_MODEL`: Default `gemini-3.5-flash-lite`
   - `DATABASE_URL`: `sqlite:///./data/voiceguard.db` (dev) or `postgresql+psycopg://...` (PostgreSQL)
   - `API_AUTH_ENABLED`: `true` (enforces `X-API-Key` / Bearer RBAC across `admin`, `auditor`, `ingest`, `viewer`)
   - `API_KEY_ADMIN`, `API_KEY_AUDITOR`, `API_KEY_INGEST`, `API_KEY_VIEWER`: Role API keys
   - `WHISPER_MODEL_SIZE`, `WHISPER_DEVICE`, `WHISPER_COMPUTE_TYPE`: Default `base`, `auto` (falls back to `cpu`/`int8` if CUDA DLLs absent)
2. Install dependencies:
   ```powershell
   uv sync
   cd frontend; npm install
   ```

---

## API Endpoints

- `GET /api/v1/health` — Service & DB readiness, active policy count, Gemini config status (public)
- `POST /api/v1/calls` — Idempotent call ingestion (JSON transcript/segments or multipart `.wav`/`.mp3` stream)
- `GET /api/v1/calls` & `GET /api/v1/calls/{call_id}` — Paginated calls and detailed segments/audits
- `GET /api/v1/calls/{call_id}/audio` — Authenticated audio stream for browser playback
- `POST /api/v1/calls/{call_id}/transcribe` — Standalone/retry Faster-Whisper transcription
- `POST /api/v1/calls/{call_id}/audit` — Idempotent sync (`201`) or async queued (`202`) audit execution
- `GET /api/v1/audits` & `GET /api/v1/audits/{audit_run_id}` — Full explainable audit reports
- `GET /api/v1/violations` — Filterable violations (`severity`, `category`, `search`, `escalated`)
- `GET /api/v1/escalations` & `POST /api/v1/escalations/{id}/acknowledge|resolve` — Escalation lifecycle
- `GET /api/v1/policies`, `POST /api/v1/policies`, `PATCH /api/v1/policies/{id}` — Versioned policy management
- `GET /api/v1/metrics/overview` — Real DB KPIs, risk distribution, latency percentiles, worker & Whisper telemetry

---

## Execution, Testing & Benchmarks

- **Run Backend (PowerShell):** `$env:PYTHONPATH="backend"; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000`
- **Run Frontend (PowerShell):** `cd frontend; npm.cmd run dev` (opens `http://127.0.0.1:5173`, proxying `/api` to `:8000`)
- **Docker Full Stack:** `docker compose up --build -d` (or `make docker-up`)
- **Run Full Test Suite:** `.\.venv\Scripts\python.exe -m pytest -v -rs --tb=short`
- **Frontend Checks:** `cd frontend; npm.cmd run typecheck; npm.cmd run build`
- **Run Benchmarks:** `.\.venv\Scripts\python.exe benchmarks\run_benchmarks.py` (or `locust -f tests/performance/locustfile.py` on Linux/Docker). See [benchmarks/RESULTS.md](benchmarks/RESULTS.md) for measured numbers.

---

## Known Limitations

1. **Live Gemini Verification Pending Key:** In environments without `GEMINI_API_KEY` configured in `.env`, the live Gemini API test skips cleanly and compliant calls report `REQUIRES_REVIEW` (`AI=UNAVAILABLE`) rather than fabricating AI findings.
2. **No Speaker Diarization:** Faster-Whisper transcription assigns `speaker="unknown"` instead of fabricating speaker labels.
3. **Single-Node SQLite Bottleneck:** Local SQLite WAL saturates on concurrent writes (`p99 = 1.72s` at 16 users); PostgreSQL + horizontal worker processes are required for production 100k calls/day scale.
4. **Windows Host Constraints:** Windows Application Control on this machine blocks `geventhttpclient._parser.pyd` (`locust` fallback to `httpx.AsyncClient` driver) and CUDA runtime DLLs are absent (automatic CPU `int8` fallback); Docker Desktop was not installed on this host so container builds were not executed locally.

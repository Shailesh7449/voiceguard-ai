# VoiceGuard AI

**AI-Powered Voice Agent Safety, Fraud Detection & Deterministic Invariant Verification Platform**  
*(Yubi Engineering Campus Challenge — Problem 4)*

VoiceGuard AI ingests customer-support and banking call recordings (`.wav`, `.mp3`) or transcripts, transcribes speech asynchronously using **Faster-Whisper** with live progress and ETA tracking, evaluates **Google Gemini (`google-genai`)** semantic safety & fraud context behind prompt-injection delimiters, independently verifies **7 deterministic compliance invariants (`INV-001`–`INV-007`)**, computes separate **Fraud Risk** and **Policy Violation** scores, triggers mandatory escalations on critical breaches, and surfaces full timestamped audio-evidence forensics in a **React 19 + TypeScript** dashboard.

---

## Key Capabilities

- **Unified Open-Access Evaluation Dashboard:** Ready out of the box without mandatory login barriers (`API_AUTH_ENABLED=false` default) across six operational views: **Overview**, **Live Monitoring**, **Violation Center**, **Call Inspector**, **Policy Manager**, and **System Health**. Optional RBAC (`X-API-Key` / `Bearer` across `admin`, `auditor`, `ingest`, `viewer`) remains available for production deployment.
- **Asynchronous Long-Audio Queue (`ProcessingJob`):** Streams `.wav`/`.mp3` uploads to disk with XHR transfer progress, returns immediately with a persistent job (`UPLOADED -> QUEUED -> TRANSCRIBING -> TRANSCRIBED -> AUDITING -> COMPLETED | FAILED`), reports live Faster-Whisper progress, blended historical/live RTF ETAs, recovers interrupted jobs across restarts, and retries failed jobs safely.
- **Context-Aware Fraud & Social Engineering Detection:** Identifies bank impersonation, OTP/PIN harvesting, safe-account APP scams, UPI/QR & remote-access scams, coercion/secrecy directives, fake KYC/refunds, phishing links, and account takeover while filtering out customers legitimately reporting prior fraud or benign non-financial speech.
- **7 Deterministic Invariants & Dual Explainable Scoring:** Independently enforces `INV-001`–`INV-007`, locks every violation and fraud indicator to verified transcript segments + SHA-256 hashes, computes independent **Fraud Risk Score (`0–100`)** and **Policy Violation Score (`0–100`)**, and clearly labels uncalibrated (`heuristic` / `model_reported`) vs validated logistic confidence.
- **Synchronized Call Inspector:** Waveform scrubber with clickable evidence pins, auto-scrolling & highlighted transcript segments synced to audio playback (`T+...s`), 7-invariant verification matrix, and remediation guidance.

---

## Architecture

```mermaid
flowchart LR
  UI["React 19 + Vite + TS Dashboard"] -->|REST + XHR Progress| API["FastAPI Gateway + Rate Limiter + Optional RBAC"]
  API --> ING["Call Ingestion & Magic-Byte Validation"]
  ING -->|Audio on Disk| DISK[("Audio Filesystem")]
  ING --> DB[("SQLite WAL / PostgreSQL")]
  API --> POOL["Bounded Async Worker Pool"]
  POOL --> WHISPER["Faster-Whisper (Incremental Segment Progress)"]
  POOL --> GEMINI["Gemini Auditor (Prompt-Guard Nonce Isolation)"]
  WHISPER --> FRAUD["Contextual Fraud Engine"]
  WHISPER --> INV["Deterministic Invariants (INV-001..INV-007)"]
  GEMINI --> FRAUD
  GEMINI --> INV
  FRAUD --> RISK["Dual Scoring Engine (Fraud + Policy + Critical Override)"]
  INV --> RISK
  RISK --> DB
```

---

## Technology Stack

- **Backend:** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 (SQLite WAL dev / PostgreSQL `psycopg` prod), `google-genai`, `faster-whisper` (`ctranslate2`, `av`), `uv`
- **Frontend:** React 19, Vite 6, TypeScript, Tailwind CSS v4, Radix UI, Recharts, Lucide Icons
- **Testing & Benchmarking:** `pytest`, `pytest-asyncio`, `hypothesis`, `locust`, `httpx`, Playwright
- **Containerization:** Docker, Docker Compose (`postgres:16-alpine`, `backend`, Nginx `frontend`), `Makefile`

---

## Setup & Environment Variables

1. Copy `.env.example` to `.env` (never commit `.env`):
   ```powershell
   copy .env.example .env
   ```
2. Configure environment variables cleanly in `.env`:
   - `GEMINI_API_KEY`: Google Gemini API key (if omitted, deterministic fraud + invariant checks still run and AI status reports `UNAVAILABLE`).
   - `GEMINI_MODEL`: Default `gemini-3.5-flash-lite` (`GEMINI_TIMEOUT_SECONDS=30`/`45`, `GEMINI_MAX_RETRIES=2`).
   - `DATABASE_URL`: `sqlite:///./data/voiceguard.db` (dev) or `postgresql+psycopg://...` (PostgreSQL).
   - `API_AUTH_ENABLED`: `false` by default for open-access challenge evaluation; set `true` and rotate `API_KEY_ADMIN`, `API_KEY_AUDITOR`, `API_KEY_INGEST`, `API_KEY_VIEWER` for production RBAC.
   - `MAX_AUDIO_FILE_SIZE_BYTES`: Upload cap in bytes (`26214400` in `.env.example`, configurable up to `104857600`).
   - `WHISPER_MODEL_SIZE`, `WHISPER_DEVICE`, `WHISPER_COMPUTE_TYPE`: Default `base`, `auto` (falls back cleanly to `cpu` / `int8` when CUDA DLLs are unavailable).
   - `RATE_LIMIT_ENABLED`, `RATE_LIMIT_WRITE_RPM`, `RATE_LIMIT_READ_RPM`: Sliding-window request protection (`60` writes/min, `300` reads/min).
3. Install dependencies:
   ```powershell
   uv sync
   cd frontend; npm install
   ```

---

## Running & Analysing Audio

- **Backend Server:**
  ```powershell
  $env:PYTHONPATH="backend"; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
  ```
- **Frontend Server:**
  ```powershell
  cd frontend; npm run dev
  ```
  Open `http://127.0.0.1:5173`.
- **Docker Full Stack:**
  ```bash
  docker compose up --build -d
  ```
- **Upload & Analyse Audio:** Click **Ingest Call** (or **Upload Audio** on **Live Monitoring**), drop one or more `.wav`/`.mp3` files, observe HTTP transfer `%`, follow real-time Faster-Whisper segment progress + ETA in **Live Monitoring**, and click **Inspect** to scrub audio and review fraud findings, policy violations, and the 7 invariants.

---

## API Endpoints

- `GET /api/v1/health` — Readiness, active policies, Gemini config status, `open_access`, and `max_audio_file_size_bytes` (no secrets exposed)
- `POST /api/v1/calls?auto_process=true|false` — Idempotent transcript JSON or streaming `.wav`/`.mp3` upload
- `GET /api/v1/calls` & `GET /api/v1/calls/{call_id}` — Paginated calls, segments, audit runs, and `processing_job` progress
- `GET /api/v1/calls/{call_id}/audio` — Range/stream audio playback
- `POST /api/v1/calls/{call_id}/transcribe` — Standalone/retry Faster-Whisper transcription
- `POST /api/v1/calls/{call_id}/audit` — Idempotent sync (`201`) or queued async (`202`) audit
- `GET /api/v1/jobs`, `GET /api/v1/jobs/{job_id}`, `POST /api/v1/jobs/{job_id}/retry`, `POST /api/v1/calls/{call_id}/retry` — Persistent job queue telemetry and safe retries
- `GET /api/v1/audits` & `GET /api/v1/audits/{audit_run_id}` — Complete explainable audit reports
- `GET /api/v1/violations`, `GET /api/v1/escalations`, `POST /api/v1/escalations/{id}/acknowledge|resolve` — Compliance & escalation workflow
- `GET /api/v1/policies`, `POST /api/v1/policies`, `PATCH /api/v1/policies/{id}` — Versioned policy management
- `GET /api/v1/metrics/overview` — Deduplicated portfolio KPIs, p50/p95/p99 audit latency, fraud risk stats, and STT telemetry

---

## Testing & Benchmarks

- **Backend Suite:** `.\.venv\Scripts\python.exe -m pytest -v -rs --tb=short` (or exclude `tests/unit/test_risk_and_evidence.py` if host Windows App Control blocks `hypothesis._native`)
- **Frontend Verification:** `cd frontend; npm run typecheck; npm run build`
- **Benchmarks:** See [benchmarks/RESULTS.md](benchmarks/RESULTS.md) and run `.\.venv\Scripts\python.exe benchmarks\run_benchmarks.py`

---

## Known Limitations & Public Demo Security Considerations

1. **Open-Access Demo Scope:** Unified open-access mode (`API_AUTH_ENABLED=false`) is designed strictly for challenge evaluation and demonstration. Do **not** upload confidential customer PII/audio or expose this mode on production networks without enabling `API_AUTH_ENABLED=true`, rotating API keys, placing the service behind TLS, and configuring PostgreSQL.
2. **No Speaker Diarization:** Faster-Whisper outputs `speaker="unknown"` for raw audio without pyannote diarization rather than fabricating speaker labels.
3. **Uncalibrated Confidence Scores:** Default confidence values reflect `heuristic` / `model_reported` scores (`calibrated_confidence=null`) unless calibrated with a labeled holdout dataset (`ValidatedLogisticCalibrator`).
4. **Single-Node SQLite Contention:** Local SQLite WAL saturates under concurrent heavy writes; PostgreSQL (`docker-compose.yml`) and horizontal worker scaling are required for high-throughput production workloads.

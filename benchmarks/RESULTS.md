# VoiceGuard AI — Empirical Benchmark Results

## 1. Theoretical Design Capacity vs. Measured Local Performance

| Capacity Tier | Scope | Figures |
| :--- | :--- | :--- |
| **1. Theoretical Design Target** | 100,000 calls/day horizontal target | `~1.16 calls/sec` avg; `~11.6 calls/sec` at 10x burst |
| **2. Simulated Workload** | Local HTTP mixed ingestion + sync/async audit + dashboard polling | Normal (`2` concurrent users, `15s`) & 10x Burst (`16` concurrent users, `15s`) |
| **3. Measured Local Performance** | Single-node Windows (`16` logical CPUs), `1` Uvicorn worker, SQLite WAL, deterministic engine (`GEMINI_API_KEY` unset) | See tables below (`0.0%` HTTP error rate; up to `93.55 req/s` / `37.39 calls/s`) |
| **4. Proven Production Capacity** | Multi-node PostgreSQL + distributed workers + live Gemini + Whisper | **Not yet proven in production** (local single-node benchmark does not prove distributed production scale) |

## 2. Driver Note (Locust vs. Local Fallback)

- `tests/performance/locustfile.py` implements the full `VoiceGuardUser(HttpUser)` Locust scenario.
- On this Windows host, Windows Application Control blocked `geventhttpclient._parser.pyd` (`ImportError: DLL load failed while importing _parser: An Application Control policy has blocked this file`), preventing `locust` from starting locally.
- `benchmarks/run_benchmarks.py` automatically executed the identical request mix and concurrency profile via `httpx.AsyncClient` and recorded real CSV/JSON telemetry. Run `locust -f tests/performance/locustfile.py` directly on Linux/Docker environments.

## 3. Measured HTTP & Audit Throughput (Transcript Pipeline, Local SQLite)

| Scenario | Users | Duration | Total Req | Throughput | p50 | p95 | p99 | Max | Error Rate | Peak Worker Util | Peak Queue Backlog |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Normal Workload** | `2` | `15s` | `152` | `10.06 req/s` (`4.04 calls/s`) | `15.18 ms` | `29.34 ms` | `39.79 ms` | `201.10 ms` | `0.0%` | `0/4` (`0%`, `16` async completed) | `0` |
| **10x Burst Workload** | `16` | `15s` | `1,436` | `93.55 req/s` (`37.39 calls/s`) | `107.34 ms` | `187.32 ms` | `348.98 ms` | `2,819.54 ms` | `0.0%` | `1/4` (`25%`, `161` async completed) | `1` |

## 4. Measured Speech Transcription (Faster-Whisper `base`, CPU `int8`)

- **Host:** `16` logical CPU cores (`cublas64_12.dll` / `cudnn64_9.dll` absent → automatic `cpu` `int8` fallback).
- `sample_pii_leak.wav` (`14.282s` WAV, cold model load): `1,739.09 ms` (`RTF = 0.1218`).
- `sample_compliant.mp3` (`12.168s` MP3, warm model): `593.14 ms` (`RTF = 0.0487`, ~20.5x faster than real time).

## 5. Observed Bottlenecks

1. **SQLite Write-Lock Contention:** Under `16` concurrent writers, `POST /api/v1/calls` p99 jumped from `26.79 ms` to `1,718.88 ms` (`max 2,819.54 ms`) due to SQLite's single-writer lock. Production deployments must use PostgreSQL (`docker-compose.yml` configures `postgres:16-alpine`).
2. **Overview Metrics Scan:** `GET /api/v1/metrics/overview` p99 rose to `1,337.69 ms` under concurrent writes; pre-aggregated rollups or read replicas are needed at high scale.
3. **External LLM & Speech Compute:** Measured HTTP runs excluded Gemini API network RTT (`~400–1,500 ms`) and Whisper inference (`~0.05–0.12x` RTF on CPU).

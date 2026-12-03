"""Automated benchmark runner: attempts Locust first and falls back to httpx.AsyncClient if Windows App Control blocks geventhttpclient._parser."""

import asyncio
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from uuid import uuid4

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
BENCH_DIR = REPO_ROOT / "benchmarks"
LOCUSTFILE = REPO_ROOT / "tests" / "performance" / "locustfile.py"
PYTHON_EXE = sys.executable
API_KEY = "vg-dev-admin-key-change-me"

SAMPLE_TRANSCRIPTS = [
    (
        "Agent: Hello, I am recording this call for quality assurance. Do you consent?\n"
        "Customer: Yes, I consent.\n"
        "Agent: Please verify your date of birth.\n"
        "Customer: April 12, 1988.\n"
        "Agent: Thank you for verifying. Your card ending in 4444 is active."
    ),
    (
        "Customer: Can you confirm my SSN?\n"
        "Agent: Sure, your SSN on file is 123-45-6789 and your PIN is 4829."
    ),
    (
        "Customer: Someone stole my card, this is fraud!\n"
        "Agent: Please wait a few days and check your statement."
    ),
]


def _wait_for_server(base_url: str, timeout_s: float = 20.0) -> None:
    deadline = time.perf_counter() + timeout_s
    while time.perf_counter() < deadline:
        try:
            r = httpx.get(f"{base_url}/api/v1/health", timeout=2.0)
            if r.status_code == 200:
                return
        except Exception:
            pass
        time.sleep(0.3)
    raise RuntimeError("Uvicorn benchmark server failed to become healthy.")


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(round((pct / 100.0) * (len(sorted_vals) - 1)))))
    return round(sorted_vals[idx], 2)


def _locust_importable() -> tuple[bool, str | None]:
    env = os.environ.copy()
    env["PURE_PYTHON"] = "1"
    probe = subprocess.run(
        [PYTHON_EXE, "-c", "import locust"],
        env=env,
        capture_output=True,
        text=True,
    )
    if probe.returncode == 0:
        return True, None
    return False, (probe.stderr or probe.stdout).strip().splitlines()[-1]


def _parse_aggregated_csv(csv_path: Path) -> dict:
    with csv_path.open("r", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    agg = next(r for r in rows if r["Name"] == "Aggregated")
    total_reqs = int(agg["Request Count"])
    failures = int(agg["Failure Count"])
    return {
        "requests": total_reqs,
        "failures": failures,
        "error_rate_pct": round((failures / total_reqs) * 100.0, 2) if total_reqs else 0.0,
        "rps": round(float(agg["Requests/s"]), 2),
        "p50_ms": float(agg["50%"]),
        "p95_ms": float(agg["95%"]),
        "p99_ms": float(agg["99%"]),
        "avg_ms": round(float(agg["Average Response Time"]), 2),
        "max_ms": float(agg["Max Response Time"]),
    }


async def _run_httpx_load(
    base_url: str,
    concurrency: int,
    duration_s: float,
    think_time_range: tuple[float, float],
    csv_prefix: str,
) -> dict:
    headers = {"X-API-Key": API_KEY}
    latencies_by_op: dict[str, list[float]] = {}
    failures_by_op: dict[str, int] = {}
    all_latencies: list[float] = []
    total_failures = 0
    lock = asyncio.Lock()
    deadline = time.perf_counter() + duration_s

    async def _record(name: str, ms: float, ok: bool) -> None:
        nonlocal total_failures
        async with lock:
            latencies_by_op.setdefault(name, []).append(ms)
            all_latencies.append(ms)
            if not ok:
                total_failures += 1
                failures_by_op[name] = failures_by_op.get(name, 0) + 1

    async def _worker(worker_idx: int) -> None:
        step = 0
        async with httpx.AsyncClient(base_url=base_url, timeout=30.0) as client:
            while time.perf_counter() < deadline:
                step += 1
                mod = (worker_idx + step) % 10
                transcript = SAMPLE_TRANSCRIPTS[(worker_idx + step) % len(SAMPLE_TRANSCRIPTS)]
                idem = f"bench-{csv_prefix}-{worker_idx}-{step}-{uuid4().hex[:8]}"

                if mod < 6:
                    t0 = time.perf_counter()
                    r1 = await client.post(
                        "/api/v1/calls",
                        headers=headers,
                        json={"idempotency_key": idem, "agent_id": "bench-agent", "transcript_text": transcript},
                    )
                    await _record("POST /api/v1/calls", (time.perf_counter() - t0) * 1000.0, r1.status_code in (200, 201))
                    if r1.status_code in (200, 201):
                        cid = r1.json()["id"]
                        t1 = time.perf_counter()
                        r2 = await client.post(
                            f"/api/v1/calls/{cid}/audit",
                            headers=headers,
                            json={"idempotency_key": f"a-{idem}", "async_mode": False},
                        )
                        await _record("POST /api/v1/calls/{id}/audit (sync)", (time.perf_counter() - t1) * 1000.0, r2.status_code in (200, 201))
                elif mod < 8:
                    t0 = time.perf_counter()
                    r1 = await client.post(
                        "/api/v1/calls",
                        headers=headers,
                        json={"idempotency_key": idem, "agent_id": "bench-agent", "transcript_text": transcript},
                    )
                    await _record("POST /api/v1/calls", (time.perf_counter() - t0) * 1000.0, r1.status_code in (200, 201))
                    if r1.status_code in (200, 201):
                        cid = r1.json()["id"]
                        t1 = time.perf_counter()
                        r2 = await client.post(
                            f"/api/v1/calls/{cid}/audit",
                            headers=headers,
                            json={"idempotency_key": f"a-{idem}", "async_mode": True},
                        )
                        await _record("POST /api/v1/calls/{id}/audit (async)", (time.perf_counter() - t1) * 1000.0, r2.status_code in (200, 202))
                else:
                    t0 = time.perf_counter()
                    r1 = await client.get("/api/v1/metrics/overview", headers=headers)
                    await _record("GET /api/v1/metrics/overview", (time.perf_counter() - t0) * 1000.0, r1.status_code == 200)
                    t1 = time.perf_counter()
                    r2 = await client.get("/api/v1/violations?limit=20", headers=headers)
                    await _record("GET /api/v1/violations", (time.perf_counter() - t1) * 1000.0, r2.status_code == 200)

                if think_time_range[1] > 0:
                    await asyncio.sleep(think_time_range[0])

    started = time.perf_counter()
    await asyncio.gather(*[_worker(i) for i in range(concurrency)])
    elapsed = max(0.001, time.perf_counter() - started)

    all_sorted = sorted(all_latencies)
    csv_path = BENCH_DIR / f"{csv_prefix}_stats.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["Name", "Request Count", "Failure Count", "Average Response Time", "50%", "95%", "99%", "Max Response Time", "Requests/s"])
        for op_name, vals in sorted(latencies_by_op.items()):
            s_vals = sorted(vals)
            writer.writerow([
                op_name,
                len(vals),
                failures_by_op.get(op_name, 0),
                round(sum(vals) / len(vals), 2),
                _percentile(s_vals, 50),
                _percentile(s_vals, 95),
                _percentile(s_vals, 99),
                round(max(s_vals), 2),
                round(len(vals) / elapsed, 2),
            ])
        writer.writerow([
            "Aggregated",
            len(all_latencies),
            total_failures,
            round(sum(all_latencies) / len(all_latencies), 2) if all_latencies else 0.0,
            _percentile(all_sorted, 50),
            _percentile(all_sorted, 95),
            _percentile(all_sorted, 99),
            round(max(all_sorted), 2) if all_sorted else 0.0,
            round(len(all_latencies) / elapsed, 2),
        ])
    return _parse_aggregated_csv(csv_path)


def _run_scenario(
    name: str,
    prefix: str,
    users: int,
    spawn_rate: int,
    run_time_s: int,
    think_s: float,
    base_url: str,
    use_locust: bool,
) -> dict:
    samples: list[dict] = []
    stop_flag = threading.Event()

    def _poller() -> None:
        while not stop_flag.is_set():
            try:
                r = httpx.get(
                    f"{base_url}/api/v1/metrics/overview",
                    headers={"X-API-Key": API_KEY},
                    timeout=3.0,
                )
                if r.status_code == 200:
                    wh = r.json()["worker_health"]
                    samples.append(wh)
            except Exception:
                pass
            time.sleep(0.25)

    poller_thread = threading.Thread(target=_poller, daemon=True)
    poller_thread.start()
    try:
        if use_locust:
            env = os.environ.copy()
            env["VG_BENCH_API_KEY"] = API_KEY
            env["PURE_PYTHON"] = "1"
            cmd = [
                PYTHON_EXE, "-m", "locust", "-f", str(LOCUSTFILE),
                "--headless", "--host", base_url,
                "-u", str(users), "-r", str(spawn_rate),
                "--run-time", f"{run_time_s}s",
                "--csv", str(BENCH_DIR / prefix),
                "--only-summary",
            ]
            subprocess.run(cmd, env=env, capture_output=True, text=True, check=True)
            stats = _parse_aggregated_csv(BENCH_DIR / f"{prefix}_stats.csv")
        else:
            stats = asyncio.run(
                _run_httpx_load(
                    base_url=base_url,
                    concurrency=users,
                    duration_s=float(run_time_s),
                    think_time_range=(think_s, think_s),
                    csv_prefix=prefix,
                )
            )
    finally:
        stop_flag.set()
        poller_thread.join(timeout=2.0)

    # Allow queued async jobs brief drain check
    time.sleep(0.5)
    final_metrics = httpx.get(
        f"{base_url}/api/v1/metrics/overview",
        headers={"X-API-Key": API_KEY},
        timeout=5.0,
    ).json()

    peak_workers = max((s["active_workers"] for s in samples), default=0)
    max_workers = max((s["max_workers"] for s in samples), default=4)
    peak_backlog = max((s["queue_backlog"] for s in samples), default=0)

    return {
        "scenario": name,
        "driver": "locust" if use_locust else "httpx.AsyncClient (Locust-equivalent fallback)",
        "users": users,
        "run_time_seconds": run_time_s,
        **stats,
        "peak_active_workers": peak_workers,
        "max_workers": max_workers,
        "peak_worker_utilization_pct": round((peak_workers / max_workers) * 100.0, 1) if max_workers else 0.0,
        "peak_queue_backlog": peak_backlog,
        "worker_processed_async": final_metrics["worker_health"]["processed_count"],
        "worker_failed_async": final_metrics["worker_health"]["failed_count"],
        "db_total_calls": final_metrics["total_calls"],
        "db_completed_audits": final_metrics["completed_audits"],
    }


def main() -> None:
    BENCH_DIR.mkdir(parents=True, exist_ok=True)
    locust_ok, locust_err = _locust_importable()

    tmp_dir = Path(tempfile.mkdtemp(prefix="vg_bench_"))
    port = 8095
    base_url = f"http://127.0.0.1:{port}"

    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO_ROOT / "backend")
    env["DATABASE_URL"] = f"sqlite:///{(tmp_dir / 'bench.db').as_posix()}"
    env["AUDIO_STORAGE_DIR"] = str(tmp_dir / "audio")
    env["GEMINI_API_KEY"] = ""
    env["LOG_LEVEL"] = "WARNING"
    env["MAX_CONCURRENT_AUDITS"] = "4"

    server = subprocess.Popen(
        [
            PYTHON_EXE, "-m", "uvicorn", "app.main:app",
            "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning",
        ],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    try:
        _wait_for_server(base_url)
        normal = _run_scenario(
            name="Normal Workload (~100k calls/day baseline)",
            prefix="normal",
            users=2,
            spawn_rate=2,
            run_time_s=15,
            think_s=0.35,
            base_url=base_url,
            use_locust=locust_ok,
        )
        burst = _run_scenario(
            name="10x Burst Workload",
            prefix="burst",
            users=16,
            spawn_rate=8,
            run_time_s=15,
            think_s=0.05,
            base_url=base_url,
            use_locust=locust_ok,
        )
        summary = {
            "locust_available_locally": locust_ok,
            "locust_block_reason": locust_err,
            "measured_environment": {
                "os": sys.platform,
                "cpu_count": os.cpu_count(),
                "database": "SQLite WAL (local single-node)",
                "uvicorn_workers": 1,
                "max_concurrent_audits": 4,
                "ai_mode": "Deterministic invariants active; GEMINI_API_KEY unset (excludes external Gemini API RTT)",
            },
            "theoretical_design_targets": {
                "daily_calls": 100000,
                "avg_arrival_rps": 1.16,
                "burst_10x_rps": 11.6,
            },
            "scenarios": [normal, burst],
        }
        (BENCH_DIR / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(json.dumps(summary, indent=2))
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()

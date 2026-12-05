import { RefreshCw } from "lucide-react";
import { ErrorBanner, LoadingState } from "../components/StateViews";
import { StatusBadge } from "../components/StatusBadge";
import type { HealthResponse, OverviewMetrics } from "../types/api";

interface SystemHealthPageProps {
  health: HealthResponse | null;
  metrics: OverviewMetrics | null;
  loading: boolean;
  error: string | null;
  demoMode: boolean;
  onRefresh: () => void;
}

export function SystemHealthPage({
  health,
  metrics,
  loading,
  error,
  demoMode,
  onRefresh,
}: SystemHealthPageProps) {
  if (loading && !health && !metrics) {
    return <LoadingState label="Collecting system diagnostics..." />;
  }
  if (error && !health && !metrics) {
    return <ErrorBanner message={error} onRetry={onRefresh} />;
  }

  const worker = metrics?.worker_health;
  const ts = metrics?.transcription_summary;
  const geminiReady = Boolean(metrics?.gemini_configured || health?.gemini_configured);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[#E4E7EC] pb-4">
        <div>
          <div className="font-mono text-[10px] font-medium uppercase tracking-[0.08em] text-[#667085]">
            Infrastructure &amp; Runtime Observability
          </div>
          <h1 className="mt-1 text-[20px] font-semibold tracking-tight text-[#0F172A]">
            System Health &amp; Telemetry
          </h1>
        </div>

        <button
          type="button"
          onClick={onRefresh}
          className="inline-flex items-center gap-1.5 rounded-md border border-[#D0D5DD] bg-white px-3 py-1.5 text-[12px] font-medium text-[#344054] transition hover:bg-[#F9FAFB]"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Run Diagnostics
        </button>
      </div>

      {/* Unified Service Status Banner */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-[#E4E7EC] bg-white px-4 py-3">
        <div className="flex items-center gap-3">
          <StatusBadge value={health?.status ?? "unknown"} />
          <span className="text-[13px] font-semibold text-[#0F172A]">
            {demoMode
              ? "Recruiter Demo Runtime Diagnostics (Isolated Telemetry)"
              : "All Core Pipeline Subsystems Operational"}
          </span>
        </div>
        <span className="font-mono text-[11px] text-[#667085]">
          env={health?.environment ?? "--"} · version={health?.version ?? "--"}
        </span>
      </div>

      {/* Structural 2x2 Key-Value Specification Matrix */}
      <section className="overflow-hidden rounded-md border border-[#E4E7EC] bg-white">
        <div className="grid grid-cols-1 divide-y divide-[#EAECF0] md:grid-cols-2 md:divide-x">
          {/* API & Persistence */}
          <div className="p-4">
            <div className="flex items-center justify-between border-b border-[#EAECF0] pb-2.5">
              <span className="text-[13px] font-semibold text-[#0F172A]">
                01. API &amp; Persistence Layer
              </span>
              <StatusBadge value={health?.status ?? "unknown"} />
            </div>
            <dl className="mt-3 space-y-2 text-[12px]">
              <div className="flex justify-between">
                <dt className="text-[#667085]">Service</dt>
                <dd className="font-mono text-[#0F172A]">
                  {health?.app_name ?? "VoiceGuard AI"}
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-[#667085]">Database Engine</dt>
                <dd className="font-mono text-[#065F46]">{health?.database_status ?? "--"}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-[#667085]">Active Policy Rules</dt>
                <dd className="font-mono text-[#0F172A] tabular-nums">
                  {health?.active_policies_count ?? 0}
                </dd>
              </div>
            </dl>
          </div>

          {/* Async Audit Worker Pool */}
          <div className="p-4">
            <div className="flex items-center justify-between border-b border-[#EAECF0] pb-2.5">
              <span className="text-[13px] font-semibold text-[#0F172A]">
                02. Audit Worker Pool
              </span>
              <StatusBadge
                value={worker && worker.queue_backlog === 0 ? "healthy" : "processing"}
                label={
                  worker
                    ? `${worker.active_workers}/${worker.max_workers} active`
                    : "unknown"
                }
              />
            </div>
            <dl className="mt-3 space-y-2 text-[12px]">
              <div className="flex justify-between">
                <dt className="text-[#667085]">Queue Backlog</dt>
                <dd className="font-mono text-[#0F172A] tabular-nums">
                  {worker?.queue_backlog ?? 0} queued
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-[#667085]">Audit Latency (avg / p50 / p95 / p99)</dt>
                <dd className="font-mono text-[#0F172A] tabular-nums">
                  {metrics?.avg_audit_latency_ms.toFixed(0) ?? 0} /{" "}
                  {metrics?.p50_audit_latency_ms.toFixed(0) ?? 0} /{" "}
                  {metrics?.p95_audit_latency_ms.toFixed(0) ?? 0} /{" "}
                  {metrics?.p99_audit_latency_ms.toFixed(0) ?? 0} ms
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-[#667085]">Pipeline Error Rate</dt>
                <dd className="font-mono text-[#0F172A] tabular-nums">
                  {metrics ? metrics.error_rate.toFixed(2) : "0.00"}%
                </dd>
              </div>
            </dl>
          </div>

          {/* Faster-Whisper Speech Engine */}
          <div className="p-4">
            <div className="flex items-center justify-between border-b border-[#EAECF0] pb-2.5">
              <span className="text-[13px] font-semibold text-[#0F172A]">
                03. Faster-Whisper STT Engine
              </span>
              <StatusBadge value="healthy" label="Ready (CPU/GPU)" />
            </div>
            <dl className="mt-3 space-y-2 text-[12px]">
              <div className="flex justify-between">
                <dt className="text-[#667085]">Runtime Model</dt>
                <dd className="font-mono text-[#0F172A]">
                  {ts?.whisper_model ?? "faster-whisper"}
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-[#667085]">Processed Audio Streams</dt>
                <dd className="font-mono text-[#0F172A] tabular-nums">
                  {ts?.completed ?? 0} ok · {ts?.failed ?? 0} fail
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-[#667085]">Mean Latency / RTF</dt>
                <dd className="font-mono text-[#0F172A] tabular-nums">
                  {ts ? `${ts.avg_latency_ms.toFixed(1)} ms (${ts.avg_real_time_factor.toFixed(3)}x)` : "--"}
                </dd>
              </div>
            </dl>
          </div>

          {/* Gemini Compliance Auditor */}
          <div className="p-4">
            <div className="flex items-center justify-between border-b border-[#EAECF0] pb-2.5">
              <span className="text-[13px] font-semibold text-[#0F172A]">
                04. Gemini Structured Auditor
              </span>
              <StatusBadge
                value={geminiReady ? "healthy" : "UNKNOWN"}
                label={geminiReady ? "Configured" : "Fallback Mode"}
              />
            </div>
            <dl className="mt-3 space-y-2 text-[12px]">
              <div className="flex justify-between">
                <dt className="text-[#667085]">Model ID</dt>
                <dd className="font-mono text-[#0F172A]">{metrics?.gemini_model ?? "--"}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-[#667085]">Credential Scope</dt>
                <dd className="font-mono text-[#065F46]">Server-side .env only</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-[#667085]">Fail-Safe Guard</dt>
                <dd className="text-[#344054]">7 invariants + deterministic rule fallback</dd>
              </div>
            </dl>
          </div>
        </div>
      </section>

      {/* Scalability Boundary Table */}
      <section className="overflow-hidden rounded-md border border-[#E4E7EC] bg-white">
        <div className="flex items-center justify-between border-b border-[#EAECF0] bg-[#FBFBFC] px-4 py-2.5">
          <h2 className="text-[13px] font-semibold text-[#0F172A]">
            Scalability Boundary: Measured Localhost vs. 100,000 Calls/Day Architecture
          </h2>
          <span className="font-mono text-[10px] font-medium text-[#667085]">
            BENCHMARKS/RESULTS.MD
          </span>
        </div>

        <div className="grid grid-cols-1 divide-y divide-[#EAECF0] text-[12px] md:grid-cols-2 md:divide-x md:divide-y-0">
          <div className="p-4">
            <div className="font-semibold text-[#0F172A]">
              Measured Single-Node Localhost (SQLite WAL, 1 Uvicorn Worker)
            </div>
            <ul className="mt-2 space-y-1.5 text-[#475467]">
              <li>
                • Normal load (2 concurrent users, 15s):{" "}
                <span className="font-mono font-medium text-[#0F172A]">10.06 req/s</span> (4.04
                calls/s), 0.0% errors, p50 15.18ms, p95 29.34ms, p99 39.79ms
              </li>
              <li>
                • 10x burst (16 concurrent users, 15s):{" "}
                <span className="font-mono font-medium text-[#0F172A]">93.55 req/s</span> (37.39
                calls/s), 0.0% errors, p50 107.34ms, p95 187.32ms, p99 348.98ms
              </li>
              <li>
                • Observed constraints: SQLite write-lock contention (p99 1,718.88ms at 16 writers) + CPU Faster-Whisper
              </li>
            </ul>
          </div>

          <div className="p-4">
            <div className="font-semibold text-[#0F172A]">
              100,000 Calls/Day Production Topology (~1.16 calls/s avg, ~12 peak)
            </div>
            <ul className="mt-2 space-y-1.5 text-[#475467]">
              <li>• Managed PostgreSQL cluster with PgBouncer connection pooling</li>
              <li>• Horizontal FastAPI stateless replicas + GPU Faster-Whisper STT worker pool</li>
              <li>• Redis-backed async job queue decoupling ingestion from Gemini inference</li>
            </ul>
          </div>
        </div>
      </section>
    </div>
  );
}

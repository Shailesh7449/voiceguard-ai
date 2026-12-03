import { Cpu, Database, Gauge, Mic, RefreshCw, Server, Sparkles } from "lucide-react";
import { StatusBadge } from "../components/StatusBadge";
import { ErrorBanner, LoadingState } from "../components/StateViews";
import type { HealthResponse, OverviewMetrics } from "../types/api";

interface SystemHealthPageProps {
  health: HealthResponse | null;
  metrics: OverviewMetrics | null;
  loading: boolean;
  error: string | null;
  onRefresh: () => void;
}

export function SystemHealthPage({
  health,
  metrics,
  loading,
  error,
  onRefresh,
}: SystemHealthPageProps) {
  if (loading && !health) {
    return <LoadingState label="Checking system health..." />;
  }

  return (
    <div className="space-y-5">
      {error && <ErrorBanner message={error} onRetry={onRefresh} />}

      <div className="flex items-center justify-between rounded-xl border border-slate-800/80 bg-[#0D1322] p-4">
        <div>
          <h3 className="text-sm font-semibold text-slate-100">System Diagnostics &amp; Capacity</h3>
          <p className="text-xs text-slate-400">
            Live backend readiness, worker utilization, speech engine, and Gemini status
          </p>
        </div>
        <button
          onClick={onRefresh}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh
        </button>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {/* API & DB */}
        <div className="rounded-xl border border-slate-800/80 bg-[#0D1322] p-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Server className="h-4 w-4 text-sky-400" />
              <h4 className="text-sm font-semibold text-slate-100">FastAPI Gateway &amp; Database</h4>
            </div>
            {health && <StatusBadge value={health.status} />}
          </div>
          {health ? (
            <dl className="mt-3 grid grid-cols-2 gap-3 text-xs">
              <div>
                <dt className="text-slate-500">Environment</dt>
                <dd className="text-slate-200">{health.environment}</dd>
              </div>
              <div>
                <dt className="text-slate-500">Version</dt>
                <dd className="font-mono text-slate-200">{health.version}</dd>
              </div>
              <div>
                <dt className="text-slate-500">Database</dt>
                <dd className="mt-0.5 flex items-center gap-1.5">
                  <Database className="h-3.5 w-3.5 text-emerald-400" />
                  <StatusBadge value={health.database_status} />
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Active Policies</dt>
                <dd className="tabular-nums text-slate-200">{health.active_policies_count}</dd>
              </div>
            </dl>
          ) : (
            <p className="mt-3 text-xs text-slate-500">Health probe unavailable.</p>
          )}
        </div>

        {/* Gemini AI */}
        <div className="rounded-xl border border-slate-800/80 bg-[#0D1322] p-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-sky-400" />
              <h4 className="text-sm font-semibold text-slate-100">Gemini Semantic Auditor</h4>
            </div>
            <StatusBadge
              value={
                (metrics?.gemini_configured ?? health?.gemini_configured)
                  ? "COMPLETED"
                  : "REQUIRES_REVIEW"
              }
            />
          </div>
          <div className="mt-3 space-y-2 text-xs">
            <div className="flex justify-between">
              <span className="text-slate-500">Configured Status</span>
              <span className="text-slate-200">
                {(metrics?.gemini_configured ?? health?.gemini_configured)
                  ? "API Key Configured"
                  : "GEMINI_API_KEY Not Set (Deterministic Fallback Active)"}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-500">Model Version</span>
              <span className="font-mono text-slate-200">
                {metrics?.gemini_model || "gemini-3.5-flash-lite"}
              </span>
            </div>
          </div>
        </div>

        {/* Worker Pool & Audit Latency */}
        <div className="rounded-xl border border-slate-800/80 bg-[#0D1322] p-4">
          <div className="flex items-center gap-2">
            <Cpu className="h-4 w-4 text-sky-400" />
            <h4 className="text-sm font-semibold text-slate-100">Worker Pool &amp; Audit Latency</h4>
          </div>
          {metrics ? (
            <dl className="mt-3 grid grid-cols-2 gap-3 text-xs">
              <div>
                <dt className="text-slate-500">Active / Max Workers</dt>
                <dd className="tabular-nums text-slate-200">
                  {metrics.worker_health.active_workers} / {metrics.worker_health.max_workers}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Queue Backlog</dt>
                <dd className="tabular-nums text-slate-200">{metrics.worker_health.queue_backlog}</dd>
              </div>
              <div>
                <dt className="text-slate-500">Avg / p50 / p95 Audit Latency</dt>
                <dd className="tabular-nums text-slate-200">
                  {metrics.avg_audit_latency_ms.toFixed(1)} / {metrics.p50_audit_latency_ms.toFixed(1)} /{" "}
                  {metrics.p95_audit_latency_ms.toFixed(1)} ms
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Audit Error Rate</dt>
                <dd className="tabular-nums text-slate-200">{metrics.error_rate.toFixed(2)}%</dd>
              </div>
            </dl>
          ) : (
            <p className="mt-3 text-xs text-slate-500">Unlock operator session to view worker metrics.</p>
          )}
        </div>

        {/* Transcription Engine */}
        <div className="rounded-xl border border-slate-800/80 bg-[#0D1322] p-4">
          <div className="flex items-center gap-2">
            <Mic className="h-4 w-4 text-sky-400" />
            <h4 className="text-sm font-semibold text-slate-100">Faster-Whisper Speech Engine</h4>
          </div>
          {metrics?.transcription_summary ? (
            <dl className="mt-3 grid grid-cols-2 gap-3 text-xs">
              <div>
                <dt className="text-slate-500">Engine Config</dt>
                <dd className="truncate font-mono text-[11px] text-slate-200">
                  {metrics.transcription_summary.whisper_model}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Avg Latency / RTF</dt>
                <dd className="inline-flex items-center gap-1 tabular-nums text-slate-200">
                  <Gauge className="h-3.5 w-3.5 text-emerald-400" />
                  {metrics.transcription_summary.avg_latency_ms.toFixed(1)} ms ·{" "}
                  {metrics.transcription_summary.avg_real_time_factor.toFixed(3)}x
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Completed / Empty</dt>
                <dd className="tabular-nums text-slate-200">
                  {metrics.transcription_summary.completed} / {metrics.transcription_summary.empty_audio}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Pending / Failed</dt>
                <dd className="tabular-nums text-slate-200">
                  {metrics.transcription_summary.pending} / {metrics.transcription_summary.failed}
                </dd>
              </div>
            </dl>
          ) : (
            <p className="mt-3 text-xs text-slate-500">Unlock operator session to view speech metrics.</p>
          )}
        </div>
      </div>
    </div>
  );
}

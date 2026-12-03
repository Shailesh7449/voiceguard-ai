import { useState } from "react";
import { Loader2, Mic, Play, RefreshCw, Search } from "lucide-react";
import { apiClient, ApiError } from "../services/api";
import { StatusBadge } from "../components/StatusBadge";
import { EmptyState, ErrorBanner, LoadingState } from "../components/StateViews";
import type { CallSummary, OverviewMetrics } from "../types/api";

interface LiveMonitoringPageProps {
  calls: CallSummary[];
  metrics: OverviewMetrics | null;
  loading: boolean;
  error: string | null;
  autoRefresh: boolean;
  onToggleAutoRefresh: () => void;
  onRefresh: () => void;
  onInspectCall: (callId: string) => void;
  onOpenIngest: () => void;
}

export function LiveMonitoringPage({
  calls,
  metrics,
  loading,
  error,
  autoRefresh,
  onToggleAutoRefresh,
  onRefresh,
  onInspectCall,
  onOpenIngest,
}: LiveMonitoringPageProps) {
  const [statusFilter, setStatusFilter] = useState("");
  const [busyCallId, setBusyCallId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const filteredCalls = statusFilter
    ? calls.filter((c) => c.status === statusFilter)
    : calls;

  const handleTranscribe = async (callId: string) => {
    setBusyCallId(callId);
    setActionError(null);
    try {
      await apiClient.transcribeCall(callId, false);
      onRefresh();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.detail : "Transcription failed.");
    } finally {
      setBusyCallId(null);
    }
  };

  const handleAudit = async (callId: string, asyncMode: boolean) => {
    setBusyCallId(callId);
    setActionError(null);
    try {
      await apiClient.triggerAudit(callId, asyncMode);
      onRefresh();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.detail : "Audit trigger failed.");
    } finally {
      setBusyCallId(null);
    }
  };

  if (loading && calls.length === 0) {
    return <LoadingState label="Loading live call pipeline..." />;
  }

  return (
    <div className="space-y-5">
      {(error || actionError) && (
        <ErrorBanner message={actionError ?? error ?? ""} onRetry={onRefresh} />
      )}

      {/* Live Pipeline Counters */}
      {metrics && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          {[
            { label: "Processing Calls", val: metrics.processing_calls },
            { label: "Pending Audits", val: metrics.pending_audits },
            { label: "Completed Audits", val: metrics.completed_audits },
            { label: "Failed Audits", val: metrics.failed_audits },
            {
              label: "Worker Pool",
              val: `${metrics.worker_health.active_workers}/${metrics.worker_health.max_workers}`,
            },
            { label: "Queue Backlog", val: metrics.worker_health.queue_backlog },
          ].map((stat) => (
            <div
              key={stat.label}
              className="rounded-xl border border-slate-800/80 bg-[#0D1322] p-3.5"
            >
              <div className="text-[11px] font-medium text-slate-400">{stat.label}</div>
              <div className="mt-1 text-xl font-semibold text-slate-100 tabular-nums">
                {stat.val}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Controls */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800/80 bg-[#0D1322] p-3.5">
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-lg border border-slate-700 bg-[#070B14] px-3 py-1.5 text-xs text-slate-200 focus:border-sky-500 focus:outline-none"
          >
            <option value="">All Call States</option>
            <option value="INGESTED">INGESTED</option>
            <option value="PROCESSING">PROCESSING</option>
            <option value="AUDITED">AUDITED</option>
            <option value="REQUIRES_REVIEW">REQUIRES_REVIEW</option>
            <option value="FAILED">FAILED</option>
          </select>
          <span className="text-xs text-slate-400">
            Showing {filteredCalls.length} of {calls.length} calls
          </span>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={onToggleAutoRefresh}
            className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
              autoRefresh
                ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                : "border-slate-700 text-slate-300 hover:bg-slate-800"
            }`}
          >
            Auto-Poll (5s): {autoRefresh ? "ON" : "OFF"}
          </button>
          <button
            onClick={onRefresh}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {/* Calls Pipeline Table */}
      {filteredCalls.length === 0 ? (
        <EmptyState
          title="No calls match the selected filter"
          description="Ingest an audio recording or transcript to monitor transcription and audit progress in real time."
          actionLabel="Ingest Call"
          onAction={onOpenIngest}
        />
      ) : (
        <div className="overflow-x-auto rounded-xl border border-slate-800/80 bg-[#0D1322]">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-800 text-slate-400">
                <th className="px-4 py-3 font-medium">Call ID</th>
                <th className="px-4 py-3 font-medium">Source</th>
                <th className="px-4 py-3 font-medium">Call Status</th>
                <th className="px-4 py-3 font-medium">Transcription</th>
                <th className="px-4 py-3 font-medium">Perf (Latency / RTF)</th>
                <th className="px-4 py-3 font-medium">Segments</th>
                <th className="px-4 py-3 text-right font-medium">Pipeline Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {filteredCalls.map((call) => {
                const isBusy = busyCallId === call.id;
                return (
                  <tr key={call.id} className="hover:bg-slate-800/30">
                    <td className="px-4 py-3">
                      <div className="font-mono text-sky-300">{call.id}</div>
                      {call.external_call_id && (
                        <div className="text-[11px] text-slate-500">{call.external_call_id}</div>
                      )}
                    </td>
                    <td className="px-4 py-3 text-slate-300">
                      <span className="capitalize">{call.source_type}</span>
                      {call.audio_filename && (
                        <div className="max-w-[140px] truncate text-[11px] text-slate-500">
                          {call.audio_filename}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge value={call.status} />
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge value={call.transcription_status} />
                      {call.transcription_error && (
                        <div className="mt-1 max-w-[180px] truncate text-[11px] text-rose-300">
                          {call.transcription_error}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3 tabular-nums text-slate-300">
                      {call.transcription_latency_ms !== null
                        ? `${call.transcription_latency_ms.toFixed(0)} ms · ${call.real_time_factor?.toFixed(3) ?? "—"}x`
                        : "—"}
                    </td>
                    <td className="px-4 py-3 tabular-nums text-slate-300">{call.segment_count}</td>
                    <td className="px-4 py-3 text-right">
                      <div className="inline-flex flex-wrap justify-end gap-1.5">
                        {call.source_type === "audio" &&
                          (call.transcription_status === "PENDING" ||
                            call.transcription_status === "FAILED") && (
                            <button
                              disabled={isBusy}
                              onClick={() => handleTranscribe(call.id)}
                              className="inline-flex items-center gap-1 rounded-md border border-slate-700 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-slate-800 disabled:opacity-50"
                            >
                              {isBusy ? (
                                <Loader2 className="h-3 w-3 animate-spin" />
                              ) : (
                                <Mic className="h-3 w-3" />
                              )}
                              Transcribe
                            </button>
                          )}
                        <button
                          disabled={isBusy}
                          onClick={() => handleAudit(call.id, false)}
                          className="inline-flex items-center gap-1 rounded-md bg-sky-600/20 border border-sky-500/30 px-2.5 py-1 text-[11px] font-medium text-sky-300 hover:bg-sky-600/30 disabled:opacity-50"
                        >
                          {isBusy ? (
                            <Loader2 className="h-3 w-3 animate-spin" />
                          ) : (
                            <Play className="h-3 w-3" />
                          )}
                          Audit
                        </button>
                        <button
                          disabled={isBusy}
                          onClick={() => handleAudit(call.id, true)}
                          className="rounded-md border border-slate-700 px-2 py-1 text-[11px] text-slate-300 hover:bg-slate-800 disabled:opacity-50"
                          title="Enqueue on async worker pool"
                        >
                          Queue
                        </button>
                        <button
                          onClick={() => onInspectCall(call.id)}
                          className="inline-flex items-center gap-1 rounded-md border border-slate-700 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-slate-800"
                        >
                          <Search className="h-3 w-3" />
                          Inspect
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

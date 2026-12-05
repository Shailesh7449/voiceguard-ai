import { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  ArrowUpRight,
  Clock,
  Mic,
  RefreshCw,
  RotateCcw,
  Search,
  Upload,
} from "lucide-react";
import { EmptyState, ErrorBanner, LoadingState } from "../components/StateViews";
import { StatusBadge } from "../components/StatusBadge";
import {
  computeLiveElapsedSeconds,
  formatClockDuration,
  formatLocalCompletionTime,
} from "../lib/formatDuration";
import type { CallSummary, OverviewMetrics, ProcessingJob } from "../types/api";

interface LiveMonitoringPageProps {
  calls: CallSummary[];
  jobs: ProcessingJob[];
  metrics: OverviewMetrics | null;
  loading: boolean;
  error: string | null;
  demoMode: boolean;
  autoRefresh: boolean;
  hasActiveJobs: boolean;
  onToggleAutoRefresh: () => void;
  onRefresh: () => void;
  onInspectCall: (callId: string) => void;
  onRetryCall: (callId: string) => void;
  onOpenIngest: () => void;
}

const ACTIVE_STAGES = new Set([
  "UPLOADED",
  "QUEUED",
  "TRANSCRIBING",
  "TRANSCRIBED",
  "AUDITING",
]);

export function LiveMonitoringPage({
  calls,
  jobs,
  metrics,
  loading,
  error,
  demoMode,
  autoRefresh,
  hasActiveJobs,
  onToggleAutoRefresh,
  onRefresh,
  onInspectCall,
  onRetryCall,
  onOpenIngest,
}: LiveMonitoringPageProps) {
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [sourceFilter, setSourceFilter] = useState("ALL");
  const [search, setSearch] = useState("");
  const [retryingId, setRetryingId] = useState<string | null>(null);
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  useEffect(() => {
    if (!hasActiveJobs) return;
    setNowMs(Date.now());
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [hasActiveJobs]);

  const callById = useMemo(() => {
    const map = new Map<string, CallSummary>();
    for (const c of calls) map.set(c.id, c);
    return map;
  }, [calls]);

  const queueJobs = useMemo(() => {
    if (jobs.length > 0) {
      // Active & failed jobs first, followed by recent completed audio/transcript jobs
      return [...jobs]
        .sort((a, b) => {
          const aPri = ACTIVE_STAGES.has(a.stage) ? 0 : a.stage === "FAILED" ? 1 : 2;
          const bPri = ACTIVE_STAGES.has(b.stage) ? 0 : b.stage === "FAILED" ? 1 : 2;
          if (aPri !== bPri) return aPri - bPri;
          return Date.parse(b.created_at) - Date.parse(a.created_at);
        })
        .slice(0, 12);
    }
    return calls
      .filter((c) => c.processing_job)
      .map((c) => c.processing_job!)
      .slice(0, 12);
  }, [jobs, calls]);

  const filteredCalls = useMemo(() => {
    return calls.filter((call) => {
      if (statusFilter !== "ALL") {
        const jobStage = call.processing_job?.stage;
        if (call.status !== statusFilter && jobStage !== statusFilter) return false;
      }
      if (sourceFilter !== "ALL" && call.source_type !== sourceFilter) return false;
      if (search.trim()) {
        const needle = search.trim().toLowerCase();
        const hay = [
          call.id,
          call.external_call_id ?? "",
          call.agent_id ?? "",
          call.audio_filename ?? "",
        ]
          .join(" ")
          .toLowerCase();
        if (!hay.includes(needle)) return false;
      }
      return true;
    });
  }, [calls, statusFilter, sourceFilter, search]);

  if (loading && calls.length === 0) {
    return <LoadingState label="Loading live pipeline stream..." />;
  }
  if (error && calls.length === 0) {
    return <ErrorBanner message={error} onRetry={onRefresh} />;
  }

  const tsSummary = metrics?.transcription_summary;
  const workerHealth = metrics?.worker_health;

  const handleRetry = async (callId: string) => {
    setRetryingId(callId);
    try {
      await onRetryCall(callId);
    } finally {
      setRetryingId(null);
    }
  };

  return (
    <div className="space-y-4">
      {/* Header + Live Inline Controls */}
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[#E4E7EC] pb-4">
        <div>
          <div className="font-mono text-[10px] font-medium uppercase tracking-[0.08em] text-[#667085]">
            Asynchronous Speech &amp; Compliance Queue
          </div>
          <h1 className="mt-1 text-[20px] font-semibold tracking-tight text-[#0F172A]">
            Live Pipeline Monitoring
          </h1>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {!demoMode && (
            <button
              type="button"
              onClick={onOpenIngest}
              className="inline-flex items-center gap-1.5 rounded-md bg-[#0F172A] px-3 py-1.5 text-[12px] font-medium text-white transition hover:bg-[#1E293B]"
            >
              <Upload className="h-3.5 w-3.5" />
              Upload Audio
            </button>
          )}

          <button
            type="button"
            onClick={onToggleAutoRefresh}
            className={`inline-flex items-center gap-2 rounded-md border px-2.5 py-1.5 font-mono text-[11px] font-medium transition ${
              autoRefresh
                ? "border-[#A7F3D0] bg-[#ECFDF5] text-[#065F46]"
                : "border-[#D0D5DD] bg-white text-[#475467]"
            }`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                autoRefresh ? "bg-[#059669] animate-pulse" : "bg-[#98A2B3]"
              }`}
            />
            {autoRefresh ? (hasActiveJobs ? "STREAM 1.5S" : "STREAM 5S") : "PAUSED"}
          </button>

          <button
            type="button"
            onClick={onRefresh}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#D0D5DD] bg-white px-2.5 py-1.5 text-[12px] font-medium text-[#344054] transition hover:bg-[#F9FAFB]"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {/* Unified Compact Telemetry Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-[#E4E7EC] bg-white px-4 py-2.5">
        {tsSummary ? (
          <div className="flex flex-wrap items-center gap-x-5 gap-y-1 font-mono text-[11px] tabular-nums">
            <span className="text-[#475467]">
              COMPLETED{" "}
              <strong className="ml-1 text-[#065F46]">{tsSummary.completed}</strong>
            </span>
            <span className="text-[#475467]">
              PROCESSING{" "}
              <strong className="ml-1 text-[#1E40AF]">{tsSummary.processing}</strong>
            </span>
            <span className="text-[#475467]">
              PENDING{" "}
              <strong className="ml-1 text-[#0F172A]">{tsSummary.pending}</strong>
            </span>
            <span className="text-[#475467]">
              EMPTY{" "}
              <strong className="ml-1 text-[#92400E]">{tsSummary.empty_audio}</strong>
            </span>
            <span className="text-[#475467]">
              FAILED{" "}
              <strong className="ml-1 text-[#991B1B]">{tsSummary.failed}</strong>
            </span>
          </div>
        ) : (
          <span className="font-mono text-[11px] text-[#667085]">
            Awaiting Whisper telemetry
          </span>
        )}

        <div className="flex flex-wrap items-center gap-x-4 font-mono text-[11px] text-[#475467] tabular-nums">
          {workerHealth && (
            <span>
              Workers: {workerHealth.active_workers}/{workerHealth.max_workers} · Queue:{" "}
              {workerHealth.queue_backlog}
            </span>
          )}
          {tsSummary && (
            <span>
              {tsSummary.whisper_model} · {tsSummary.avg_real_time_factor.toFixed(2)}x RTF ·{" "}
              {tsSummary.avg_latency_ms.toFixed(0)}ms avg
            </span>
          )}
        </div>
      </div>

      {/* Asynchronous Processing Queue */}
      <section className="overflow-hidden rounded-md border border-[#E4E7EC] bg-white">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#EAECF0] bg-[#FBFBFC] px-4 py-2.5">
          <div>
            <h2 className="text-[13px] font-semibold text-[#0F172A]">
              Audio &amp; Audit Processing Queue
            </h2>
            <p className="text-[11px] text-[#667085]">
              Upload additional audio anytime — active jobs continue undisturbed on background workers.
            </p>
          </div>
          <span className="font-mono text-[11px] text-[#475467] tabular-nums">
            {queueJobs.filter((j) => ACTIVE_STAGES.has(j.stage)).length} active ·{" "}
            {queueJobs.filter((j) => j.stage === "QUEUED").length} queued ·{" "}
            {queueJobs.filter((j) => j.stage === "FAILED").length} failed
          </span>
        </div>

        {queueJobs.length === 0 ? (
          <div className="px-4 py-6 text-center text-[12px] text-[#667085]">
            No processing jobs recorded yet. Click &quot;Upload Audio&quot; to queue recordings.
          </div>
        ) : (
          <div className="divide-y divide-[#EAECF0]">
            {queueJobs.map((job) => {
              const call = callById.get(job.call_id);
              const isActive = ACTIVE_STAGES.has(job.stage);
              const isFailed = job.stage === "FAILED";
              const isDone = job.stage === "COMPLETED";
              const elapsedSec = computeLiveElapsedSeconds(
                job.started_at ?? job.queued_at,
                job.completed_at,
                job.elapsed_seconds,
                nowMs
              );

              const hasAudio =
                call?.source_type === "audio" || (job.audio_duration_seconds ?? 0) > 0;
              const remSeconds = job.estimated_remaining_seconds;
              const remainingLabel = isDone
                ? "00:00"
                : isFailed
                ? "Stopped"
                : remSeconds !== null && remSeconds !== undefined
                ? `~${formatClockDuration(remSeconds)}`
                : "Calculating estimate...";
              const completionLabel = isDone
                ? formatLocalCompletionTime(job.completed_at)
                : isFailed
                ? "Failed"
                : job.estimated_completion_at
                ? formatLocalCompletionTime(job.estimated_completion_at)
                : "Calculating estimate...";
              const pctClamped = Math.max(0, Math.min(100, job.progress_pct));

              return (
                <div
                  key={job.id}
                  className="px-4 py-3 transition hover:bg-[#F9FAFB]/70"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="truncate font-mono text-[12px] font-semibold text-[#0F172A]">
                          {call?.audio_filename ?? call?.external_call_id ?? job.call_id}
                        </span>
                        <StatusBadge value={job.stage} />
                        {job.worker_id && (
                          <span className="rounded bg-[#F1F3F6] px-1.5 py-0.5 font-mono text-[10px] text-[#475467]">
                            {job.worker_id}
                          </span>
                        )}
                        {job.attempt_count > 1 && (
                          <span className="rounded bg-[#EFF6FF] px-1.5 py-0.5 font-mono text-[10px] text-[#1E40AF]">
                            attempt {job.attempt_count}/{job.max_attempts}
                          </span>
                        )}
                      </div>

                      <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 font-mono text-[11px] text-[#475467] tabular-nums">
                        <span>
                          Call:{" "}
                          <strong className="font-medium text-[#0F172A]">
                            {call?.external_call_id ?? job.call_id}
                          </strong>
                        </span>
                        <span>
                          Duration:{" "}
                          <strong className="font-medium text-[#0F172A]">
                            {formatClockDuration(job.audio_duration_seconds ?? call?.duration_seconds)}
                          </strong>
                        </span>
                        <span>
                          Actual Elapsed:{" "}
                          <strong className="font-medium text-[#0F172A]">
                            {formatClockDuration(elapsedSec)}
                          </strong>
                        </span>
                        <span>
                          Est. Remaining:{" "}
                          <strong className="font-medium text-[#0F172A]">
                            {remainingLabel}
                          </strong>
                        </span>
                        {job.estimated_total_seconds !== null &&
                          job.estimated_total_seconds !== undefined &&
                          !isDone && (
                            <span className="text-[#667085]">
                              (Est. Total ~{formatClockDuration(job.estimated_total_seconds)}
                              {job.estimated_rtf
                                ? ` @ ${job.estimated_rtf.toFixed(2)}x RTF`
                                : ""}
                              )
                            </span>
                          )}
                        <span className="inline-flex items-center gap-1 text-[#475467]">
                          <Clock className="h-3 w-3 text-[#667085]" />
                          {isDone ? "Completed:" : "Est. Completion:"}{" "}
                          <strong className="font-medium text-[#0F172A]">
                            {completionLabel}
                          </strong>
                        </span>
                      </div>

                      {/* Real Progress Bar + Sub-stage Breakdown */}
                      <div className="mt-2 flex items-center gap-3">
                        <div className="h-2 flex-1 overflow-hidden rounded-full bg-[#EAECF0]">
                          <div
                            className={`h-full rounded-full transition-all duration-300 ${
                              isFailed
                                ? "bg-[#DC2626]"
                                : isDone
                                ? "bg-[#059669]"
                                : "bg-[#2563EB]"
                            }`}
                            style={{ width: `${pctClamped}%` }}
                          />
                        </div>
                        <span className="w-12 text-right font-mono text-[11px] font-semibold text-[#0F172A] tabular-nums">
                          {pctClamped.toFixed(0)}%
                        </span>
                      </div>

                      <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-0.5 font-mono text-[10px] text-[#667085] tabular-nums">
                        {hasAudio && (
                          <span>
                            Transcription: {job.transcription_progress_pct.toFixed(0)}% (
                            {job.processed_audio_seconds.toFixed(1)}s /{" "}
                            {(job.audio_duration_seconds ?? 0).toFixed(1)}s ·{" "}
                            {job.segments_transcribed} segments)
                          </span>
                        )}
                        <span>Audit &amp; Fraud: {job.audit_progress_pct.toFixed(0)}%</span>
                      </div>

                      {isFailed && job.error_message && (
                        <div className="mt-2 flex items-start gap-1.5 rounded border border-[#FECACA] bg-[#FEF2F2] px-2.5 py-1.5 text-[11px] text-[#991B1B]">
                          <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                          <span>
                            {job.error_stage ? `[${job.error_stage}] ` : ""}
                            {job.error_message}
                          </span>
                        </div>
                      )}
                    </div>

                    <div className="flex shrink-0 items-center gap-2">
                      {!demoMode && (isFailed || call?.status === "TRANSCRIPTION_FAILED" || call?.status === "AUDIT_FAILED") && (
                        <button
                          type="button"
                          disabled={retryingId === job.call_id}
                          onClick={() => void handleRetry(job.call_id)}
                          className="inline-flex items-center gap-1 rounded border border-[#FECACA] bg-[#FEF2F2] px-2.5 py-1 text-[11px] font-medium text-[#991B1B] transition hover:bg-[#FEE2E2] disabled:opacity-50"
                        >
                          <RotateCcw
                            className={`h-3 w-3 ${
                              retryingId === job.call_id ? "animate-spin" : ""
                            }`}
                          />
                          Retry
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => onInspectCall(job.call_id)}
                        className="inline-flex items-center gap-1 rounded border border-[#D0D5DD] bg-white px-2.5 py-1 text-[11px] font-medium text-[#344054] transition hover:bg-[#F9FAFB] hover:text-[#0F172A]"
                      >
                        {isActive ? "View Live" : "Inspect"}
                        <ArrowUpRight className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Full-width Operational Feed Container */}
      <div className="overflow-hidden rounded-md border border-[#E4E7EC] bg-white">
        {/* Inline Filter Strip */}
        <div className="flex flex-wrap items-center gap-2 border-b border-[#EAECF0] bg-[#FBFBFC] px-3 py-2.5">
          <div className="relative min-w-[220px] flex-1">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-[#667085]" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter call ID, external reference, agent, or recording filename..."
              aria-label="Filter calls"
              className="w-full rounded border border-[#D0D5DD] bg-white py-1 pl-8 pr-3 text-[12px] text-[#0F172A] placeholder:text-[#98A2B3] focus:border-[#2563EB] focus:outline-none"
            />
          </div>

          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            aria-label="Filter by call status"
            className="rounded border border-[#D0D5DD] bg-white px-2.5 py-1 text-[12px] text-[#344054] focus:border-[#2563EB] focus:outline-none"
          >
            <option value="ALL">Status: All</option>
            <option value="COMPLETED">Completed</option>
            <option value="AUDITED">Audited (Legacy)</option>
            <option value="QUEUED">Queued</option>
            <option value="INGESTED">Ingested</option>
            <option value="TRANSCRIBING">Transcribing</option>
            <option value="TRANSCRIBED">Transcribed</option>
            <option value="AUDITING">Auditing</option>
            <option value="REQUIRES_REVIEW">Requires Review</option>
            <option value="TRANSCRIPTION_FAILED">Transcription Failed</option>
            <option value="AUDIT_FAILED">Audit Failed</option>
            <option value="FAILED">Failed</option>
          </select>

          <select
            value={sourceFilter}
            onChange={(e) => setSourceFilter(e.target.value)}
            aria-label="Filter by source type"
            className="rounded border border-[#D0D5DD] bg-white px-2.5 py-1 text-[12px] text-[#344054] focus:border-[#2563EB] focus:outline-none"
          >
            <option value="ALL">Source: All</option>
            <option value="audio">Audio (WAV/MP3)</option>
            <option value="transcript">Transcript Text</option>
          </select>

          <span className="px-2 font-mono text-[11px] text-[#667085] tabular-nums">
            {filteredCalls.length} / {calls.length}
          </span>
        </div>

        {filteredCalls.length === 0 ? (
          <div className="p-6">
            <EmptyState
              title="No matching calls in pipeline"
              description="Adjust filters or ingest a new WAV/MP3 recording or transcript."
              actionLabel={!demoMode ? "Ingest Call" : undefined}
              onAction={!demoMode ? onOpenIngest : undefined}
            />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[12px]">
              <thead>
                <tr className="border-b border-[#EAECF0] bg-[#F9FAFB] text-[11px] font-medium text-[#667085]">
                  <th className="px-4 py-2 font-medium">Call Reference</th>
                  <th className="px-3 py-2 font-medium">Agent</th>
                  <th className="px-3 py-2 font-medium">Media / Source</th>
                  <th className="px-3 py-2 font-medium">Speech Processing</th>
                  <th className="px-3 py-2 font-medium">Pipeline Stage</th>
                  <th className="px-4 py-2 text-right font-medium">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#EAECF0]">
                {filteredCalls.map((call) => (
                  <tr
                    key={call.id}
                    onClick={() => onInspectCall(call.id)}
                    className="cursor-pointer transition hover:bg-[#F9FAFB]"
                  >
                    <td className="px-4 py-2">
                      <div className="font-mono text-[12px] font-medium text-[#0F172A]">
                        {call.external_call_id ?? call.id}
                      </div>
                      <div className="font-mono text-[10px] text-[#667085]">
                        {call.id} · {call.segment_count} segments
                      </div>
                    </td>
                    <td className="px-3 py-2 font-mono text-[11px] text-[#344054]">
                      {call.agent_id ?? "unassigned"}
                    </td>
                    <td className="px-3 py-2">
                      <div className="flex items-center gap-1.5 text-[#0F172A]">
                        {call.source_type === "audio" && (
                          <Mic className="h-3 w-3 shrink-0 text-[#2563EB]" />
                        )}
                        <span className="max-w-[190px] truncate font-mono text-[11px]">
                          {call.audio_filename ?? "Transcript payload"}
                        </span>
                      </div>
                      <div className="mt-0.5 flex flex-wrap items-center gap-2 font-mono text-[10px] text-[#667085] tabular-nums">
                        <span>{call.source_type}</span>
                        {call.duration_seconds !== null && (
                          <span>{formatClockDuration(call.duration_seconds)}</span>
                        )}
                        {call.low_quality_audio && (
                          <span className="text-[#D97706]">low-quality</span>
                        )}
                      </div>
                    </td>
                    <td className="px-3 py-2">
                      <StatusBadge value={call.transcription_status} />
                      {call.processing_job &&
                        ACTIVE_STAGES.has(call.processing_job.stage) && (
                          <div className="mt-1 font-mono text-[10px] text-[#1E40AF] tabular-nums">
                            {call.processing_job.progress_pct.toFixed(0)}% ·{" "}
                            {call.processing_job.processed_audio_seconds.toFixed(0)}s /{" "}
                            {(call.processing_job.audio_duration_seconds ?? 0).toFixed(0)}s
                          </div>
                        )}
                      {call.transcription_latency_ms !== null && (
                        <div className="mt-1 font-mono text-[10px] text-[#667085] tabular-nums">
                          {call.transcription_latency_ms.toFixed(0)}ms
                          {call.real_time_factor !== null
                            ? ` · ${call.real_time_factor.toFixed(2)}x RTF`
                            : ""}
                          {call.mean_transcription_confidence !== null
                            ? ` · ${(call.mean_transcription_confidence * 100).toFixed(0)}% conf`
                            : ""}
                        </div>
                      )}
                      {call.transcription_error && (
                        <div className="mt-0.5 max-w-[200px] truncate text-[10px] text-[#DC2626]">
                          {call.transcription_error}
                        </div>
                      )}
                    </td>
                    <td className="px-3 py-2">
                      <StatusBadge value={call.processing_job?.stage ?? call.status} />
                    </td>
                    <td className="px-4 py-2 text-right">
                      <div className="inline-flex items-center gap-1.5">
                        {!demoMode &&
                          (call.processing_job?.stage === "FAILED" ||
                            call.status === "TRANSCRIPTION_FAILED" ||
                            call.status === "AUDIT_FAILED") && (
                            <button
                              type="button"
                              disabled={retryingId === call.id}
                              onClick={(e) => {
                                e.stopPropagation();
                                void handleRetry(call.id);
                              }}
                              className="inline-flex items-center gap-1 rounded border border-[#FECACA] bg-[#FEF2F2] px-2 py-1 text-[11px] font-medium text-[#991B1B] transition hover:bg-[#FEE2E2]"
                            >
                              <RotateCcw className="h-3 w-3" />
                              Retry
                            </button>
                          )}
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onInspectCall(call.id);
                          }}
                          className="inline-flex items-center gap-1 rounded border border-[#E4E7EC] bg-white px-2.5 py-1 text-[11px] font-medium text-[#344054] transition hover:border-[#D0D5DD] hover:text-[#0F172A]"
                        >
                          Inspect
                          <ArrowUpRight className="h-3 w-3" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

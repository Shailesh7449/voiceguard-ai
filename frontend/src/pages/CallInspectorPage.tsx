import * as Tabs from "@radix-ui/react-tabs";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Hash,
  Loader2,
  Play,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  Volume2,
} from "lucide-react";
import { AudioWaveformTimeline } from "../components/AudioWaveformTimeline";
import { EmptyState, ErrorBanner, LoadingState } from "../components/StateViews";
import { StatusBadge } from "../components/StatusBadge";
import {
  computeLiveElapsedSeconds,
  formatClockDuration,
  formatLocalCompletionTime,
} from "../lib/formatDuration";
import { ApiError, apiClient } from "../services/api";
import type {
  AuditRunDetail,
  CallDetail,
  CallSummary,
  FraudFinding,
  TranscriptSegment,
  Violation,
} from "../types/api";

function normalizeQuoteText(value: string | null | undefined): string {
  return (value ?? "").trim().toLowerCase().replace(/\s+/g, " ");
}

function findMatchingSegmentIndex(
  segments: TranscriptSegment[],
  evidenceQuote: string | null | undefined,
  timestampSeconds: number | null | undefined
): number {
  if (!segments || segments.length === 0) return -1;
  const quoteNeedle = normalizeQuoteText(evidenceQuote);
  if (quoteNeedle.length > 3) {
    const byQuote = segments.findIndex((seg) =>
      normalizeQuoteText(seg.text).includes(quoteNeedle)
    );
    if (byQuote >= 0) return byQuote;
  }
  if (timestampSeconds !== null && timestampSeconds !== undefined) {
    const exact = segments.findIndex(
      (seg) =>
        seg.start_time !== null &&
        seg.end_time !== null &&
        timestampSeconds >= seg.start_time &&
        timestampSeconds < seg.end_time
    );
    if (exact >= 0) return exact;
    const near = segments.findIndex(
      (seg) =>
        seg.start_time !== null &&
        seg.end_time !== null &&
        timestampSeconds >= seg.start_time - 0.25 &&
        timestampSeconds <= seg.end_time + 0.25
    );
    if (near >= 0) return near;
  }
  return -1;
}

interface CallInspectorPageProps {
  selectedCallId: string | null;
  calls: CallSummary[];
  demoMode: boolean;
  onSelectCall: (callId: string) => void;
  onDataChanged: () => void;
}

const IN_FLIGHT_CALL_STATES = new Set([
  "INGESTED",
  "UPLOADED",
  "QUEUED",
  "TRANSCRIBING",
  "TRANSCRIBED",
  "AUDITING",
  "PROCESSING",
]);

const PIPELINE_STEPS = [
  { key: "QUEUED", label: "Uploaded & Queued" },
  { key: "TRANSCRIBING", label: "Transcribing" },
  { key: "TRANSCRIBED", label: "Transcribed" },
  { key: "AUDITING", label: "Auditing" },
  { key: "COMPLETED", label: "Completed" },
];

export function CallInspectorPage({
  selectedCallId,
  calls,
  demoMode,
  onSelectCall,
  onDataChanged,
}: CallInspectorPageProps) {
  const [callDetail, setCallDetail] = useState<CallDetail | null>(null);
  const [auditDetail, setAuditDetail] = useState<AuditRunDetail | null>(null);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [audioError, setAudioError] = useState<string | null>(null);
  const loadedAudioCallIdRef = useRef<string | null>(null);
  const latestAudioUrlRef = useRef<string | null>(null);

  const [playbackTime, setPlaybackTime] = useState<number>(0);
  const [externalSeek, setExternalSeek] = useState<{ time: number; seq: number } | null>(
    null
  );

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [actionBusy, setActionBusy] = useState<string | null>(null);
  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const [nowMs, setNowMs] = useState<number>(() => Date.now());
  const [selectedFinding, setSelectedFinding] = useState<{
    id: string;
    segmentIndex: number;
    notice: string | null;
  } | null>(null);
  const segmentRefs = useRef<Map<number, HTMLDivElement>>(new Map());

  const activeCallId = selectedCallId ?? calls[0]?.id ?? null;

  const loadCallBundle = useCallback(
    async (callId: string, silent = false) => {
      if (!silent) {
        setLoading(true);
        setError(null);
        setAudioError(null);
        setActionMsg(null);
        setSelectedFinding(null);
        setPlaybackTime(0);
        setExternalSeek(null);
      }
      try {
        const detail = await apiClient.getCall(callId);
        setCallDetail(detail);

        const latestRun = detail.audit_runs[0];
        if (latestRun) {
          const audit = await apiClient.getAudit(latestRun.id);
          setAuditDetail(audit);
        } else {
          setAuditDetail(null);
        }

        const needAudioFetch =
          detail.source_type === "audio" &&
          (!silent || loadedAudioCallIdRef.current !== callId || !latestAudioUrlRef.current);

        if (needAudioFetch) {
          try {
            const url = await apiClient.fetchCallAudioBlobUrl(callId);
            loadedAudioCallIdRef.current = callId;
            const prevUrl = latestAudioUrlRef.current;
            latestAudioUrlRef.current = url;
            setAudioUrl(url);
            if (prevUrl && prevUrl !== url) {
              window.setTimeout(() => URL.revokeObjectURL(prevUrl), 1000);
            }
          } catch (err) {
            setAudioError(
              err instanceof ApiError ? err.detail : "Unable to load audio stream."
            );
            loadedAudioCallIdRef.current = null;
            const prevUrl = latestAudioUrlRef.current;
            latestAudioUrlRef.current = null;
            setAudioUrl(null);
            if (prevUrl) {
              window.setTimeout(() => URL.revokeObjectURL(prevUrl), 1000);
            }
          }
        } else if (detail.source_type !== "audio") {
          loadedAudioCallIdRef.current = null;
          const prevUrl = latestAudioUrlRef.current;
          latestAudioUrlRef.current = null;
          setAudioUrl(null);
          if (prevUrl) {
            window.setTimeout(() => URL.revokeObjectURL(prevUrl), 1000);
          }
        }
      } catch (err) {
        if (!silent) {
          setError(err instanceof ApiError ? err.detail : "Failed to load call dossier.");
        }
      } finally {
        if (!silent) {
          setLoading(false);
        }
      }
    },
    []
  );

  useEffect(() => {
    if (!activeCallId) return;
    void loadCallBundle(activeCallId, false);
  }, [activeCallId]); // eslint-disable-line react-hooks/exhaustive-deps

  // Auto-poll every 1.5s while call transcription/audit is active so UI never freezes at INGESTED/TRANSCRIBING
  const activeJob = callDetail?.processing_job ?? null;
  const isInFlight = Boolean(
    !demoMode &&
      callDetail &&
      (IN_FLIGHT_CALL_STATES.has(callDetail.status) ||
        callDetail.transcription_status === "PROCESSING" ||
        (activeJob &&
          ["UPLOADED", "QUEUED", "TRANSCRIBING", "TRANSCRIBED", "AUDITING"].includes(
            activeJob.stage
          )) ||
        (callDetail.audit_runs[0] &&
          ["PENDING", "PROCESSING"].includes(callDetail.audit_runs[0].status)))
  );

  useEffect(() => {
    if (!activeCallId || !isInFlight) return;
    setNowMs(Date.now());
    const tick = window.setInterval(() => setNowMs(Date.now()), 1000);
    const timer = window.setInterval(() => {
      void loadCallBundle(activeCallId, true).then(() => onDataChanged());
    }, 1500);
    return () => {
      window.clearInterval(tick);
      window.clearInterval(timer);
    };
  }, [activeCallId, isInFlight, loadCallBundle, onDataChanged]);

  useEffect(() => {
    return () => {
      if (latestAudioUrlRef.current) {
        const leftover = latestAudioUrlRef.current;
        latestAudioUrlRef.current = null;
        window.setTimeout(() => URL.revokeObjectURL(leftover), 1000);
      }
    };
  }, []);

  const requestSeek = (seconds: number | null | undefined) => {
    if (seconds === null || seconds === undefined) return;
    setExternalSeek((prev) => ({ time: seconds, seq: (prev?.seq ?? 0) + 1 }));
  };

  const handleTriggerTranscribe = async () => {
    if (!callDetail) return;
    setActionBusy("transcribe");
    setActionMsg(null);
    try {
      await apiClient.transcribeCall(callDetail.id, true);
      setActionMsg("Transcription re-run completed.");
      await loadCallBundle(callDetail.id, true);
      onDataChanged();
    } catch (err) {
      setActionMsg(
        err instanceof ApiError ? err.detail : "Transcription retry failed."
      );
    } finally {
      setActionBusy(null);
    }
  };

  const handleTriggerAudit = async () => {
    if (!callDetail) return;
    setActionBusy("audit");
    setActionMsg(null);
    try {
      await apiClient.triggerAudit(callDetail.id, true);
      setActionMsg("Background pipeline queued. Live status updates will stream below.");
      await loadCallBundle(callDetail.id, true);
      onDataChanged();
    } catch (err) {
      setActionMsg(err instanceof ApiError ? err.detail : "Audit trigger failed.");
    } finally {
      setActionBusy(null);
    }
  };

  const handleRetryPipeline = async () => {
    if (!callDetail) return;
    setActionBusy("retry");
    setActionMsg(null);
    try {
      await apiClient.retryCall(callDetail.id);
      setActionMsg("Failed job re-queued on background worker pool.");
      await loadCallBundle(callDetail.id, true);
      onDataChanged();
    } catch (err) {
      setActionMsg(err instanceof ApiError ? err.detail : "Pipeline retry failed.");
    } finally {
      setActionBusy(null);
    }
  };

  const violationsBySegment = useMemo(() => {
    const map = new Map<number, Violation[]>();
    if (!callDetail || !auditDetail) return map;
    for (const v of auditDetail.violations) {
      const idx = findMatchingSegmentIndex(
        callDetail.segments,
        v.evidence_quote,
        v.timestamp_seconds
      );
      if (idx >= 0) {
        const list = map.get(idx) ?? [];
        list.push(v);
        map.set(idx, list);
      }
    }
    return map;
  }, [callDetail, auditDetail]);

  const fraudBySegment = useMemo(() => {
    const map = new Map<number, FraudFinding[]>();
    if (!callDetail || !auditDetail?.fraud_findings) return map;
    for (const f of auditDetail.fraud_findings) {
      const idx = findMatchingSegmentIndex(
        callDetail.segments,
        f.evidence_quote,
        f.start_time
      );
      if (idx >= 0) {
        const list = map.get(idx) ?? [];
        list.push(f);
        map.set(idx, list);
      }
    }
    return map;
  }, [callDetail, auditDetail]);

  const handleNavigateFinding = (params: {
    id: string;
    quote: string;
    timestampSeconds: number | null | undefined;
    explicitSegmentIndex?: number | null;
  }) => {
    const segments = callDetail?.segments ?? [];
    let segIdx =
      params.explicitSegmentIndex !== null &&
      params.explicitSegmentIndex !== undefined &&
      params.explicitSegmentIndex >= 0 &&
      params.explicitSegmentIndex < segments.length
        ? params.explicitSegmentIndex
        : findMatchingSegmentIndex(segments, params.quote, params.timestampSeconds);

    if (segIdx < 0 && segments.length > 0 && params.timestampSeconds !== null && params.timestampSeconds !== undefined) {
      segIdx = findMatchingSegmentIndex(segments, "", params.timestampSeconds);
    }

    const seekTime =
      params.timestampSeconds !== null && params.timestampSeconds !== undefined
        ? params.timestampSeconds
        : segIdx >= 0
        ? segments[segIdx]?.start_time
        : null;

    if (seekTime !== null && seekTime !== undefined && audioUrl) {
      requestSeek(seekTime);
    }

    if (segIdx >= 0) {
      const targetEl = segmentRefs.current.get(segIdx);
      if (targetEl && typeof targetEl.scrollIntoView === "function") {
        targetEl.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    }

    let notice: string | null = null;
    if (segments.length === 0) {
      notice = "Transcript segments are unavailable for this call.";
    } else if (segIdx < 0 && (seekTime === null || seekTime === undefined)) {
      notice = "Matching transcript segment and audio timestamp are unavailable for this finding.";
    } else if (segIdx < 0) {
      notice = "Audio seeked to timestamp, but no matching transcript segment was found.";
    } else if ((seekTime === null || seekTime === undefined) && callDetail?.source_type === "audio") {
      notice = "Highlighted matching transcript segment; audio timestamp unavailable.";
    }

    setSelectedFinding({ id: params.id, segmentIndex: segIdx, notice });
  };

  const fraudFindings = auditDetail?.fraud_findings ?? [];
  const auditCompleted = auditDetail?.status === "COMPLETED";
  const auditFailed =
    auditDetail?.status === "FAILED" ||
    callDetail?.status === "TRANSCRIPTION_FAILED" ||
    callDetail?.status === "AUDIT_FAILED";

  const currentStepIdx = useMemo(() => {
    if (!callDetail) return 0;
    const stage = activeJob?.stage;
    if (stage === "COMPLETED" || callDetail.status === "AUDITED" || callDetail.status === "COMPLETED" || callDetail.status === "REQUIRES_REVIEW") {
      return 4;
    }
    if (stage === "AUDITING" || callDetail.status === "AUDITING") return 3;
    if (stage === "TRANSCRIBED" || callDetail.status === "TRANSCRIBED") return 2;
    if (stage === "TRANSCRIBING" || callDetail.status === "TRANSCRIBING" || callDetail.transcription_status === "PROCESSING") return 1;
    return 0;
  }, [callDetail, activeJob]);

  if (!activeCallId) {
    return (
      <EmptyState
        title="No call selected"
        description="Ingest an audio recording or transcript to inspect timestamps, fraud indicators, and 7 invariants."
      />
    );
  }

  return (
    <div className="space-y-4">
      {/* Zone 1: Forensic Telemetry Bar */}
      <section className="overflow-hidden rounded-md border border-[#E4E7EC] bg-white">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#EAECF0] bg-[#FBFBFC] px-4 py-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-[17px] font-semibold tracking-tight text-[#0F172A]">
                Call Inspector
              </h1>
              {callDetail && <StatusBadge value={callDetail.status} />}
              {auditCompleted && auditDetail?.fraud_risk_level && (
                <StatusBadge
                  value={auditDetail.fraud_risk_level}
                  label={`Fraud: ${auditDetail.fraud_risk_level}`}
                />
              )}
              {auditCompleted && auditDetail?.escalation_required && (
                <StatusBadge value="OPEN" label="Escalation Required" />
              )}
              {isInFlight && (
                <span className="inline-flex items-center gap-1.5 rounded border border-[#BFDBFE] bg-[#EFF6FF] px-2 py-0.5 font-mono text-[10px] font-medium text-[#1E40AF]">
                  <Loader2 className="h-3 w-3 animate-spin" />
                  Live Updating
                </span>
              )}
            </div>
            <p className="mt-0.5 font-mono text-[11px] text-[#667085]">
              {callDetail
                ? `${callDetail.external_call_id ?? callDetail.id} · lang=${
                    callDetail.language
                  }${
                    callDetail.language_probability
                      ? ` (${(callDetail.language_probability * 100).toFixed(0)}%)`
                      : ""
                  } · model=${auditDetail?.model_version ?? "pending"} · policy=v${
                    auditDetail?.policy_version ?? "--"
                  }`
                : "Loading call dossier..."}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              value={activeCallId}
              onChange={(e) => onSelectCall(e.target.value)}
              aria-label="Select call to inspect"
              className="max-w-[260px] rounded border border-[#D0D5DD] bg-white px-2.5 py-1.5 font-mono text-[12px] text-[#0F172A] focus:border-[#2563EB] focus:outline-none"
            >
              {calls.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.external_call_id ?? c.id} ({c.source_type})
                </option>
              ))}
            </select>

            {callDetail?.source_type === "audio" && (
              <button
                type="button"
                disabled={demoMode || actionBusy !== null}
                onClick={() => void handleTriggerTranscribe()}
                title={
                  demoMode
                    ? "Read-only in Demo Mode"
                    : "Re-run Faster-Whisper transcription"
                }
                className="inline-flex items-center gap-1.5 rounded border border-[#D0D5DD] bg-white px-2.5 py-1.5 text-[12px] font-medium text-[#344054] transition hover:bg-[#F9FAFB] disabled:cursor-not-allowed disabled:opacity-45"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 ${
                    actionBusy === "transcribe" ? "animate-spin" : ""
                  }`}
                />
                Re-Transcribe
              </button>
            )}

            {auditFailed && !demoMode && (
              <button
                type="button"
                disabled={actionBusy !== null}
                onClick={() => void handleRetryPipeline()}
                className="inline-flex items-center gap-1.5 rounded border border-[#FECACA] bg-[#FEF2F2] px-2.5 py-1.5 text-[12px] font-medium text-[#991B1B] transition hover:bg-[#FEE2E2] disabled:opacity-45"
              >
                <RotateCcw className={`h-3.5 w-3.5 ${actionBusy === "retry" ? "animate-spin" : ""}`} />
                Retry Failed Job
              </button>
            )}

            <button
              type="button"
              disabled={demoMode || actionBusy !== null}
              onClick={() => void handleTriggerAudit()}
              title={
                demoMode ? "Read-only in Demo Mode" : "Queue Gemini, Fraud & 7-Invariant Audit"
              }
              className="inline-flex items-center gap-1.5 rounded bg-[#0F172A] px-3 py-1.5 text-[12px] font-medium text-white transition hover:bg-[#1E293B] disabled:cursor-not-allowed disabled:opacity-45"
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              {actionBusy === "audit" ? "Queuing..." : "Run Audit"}
            </button>
          </div>
        </div>

        {/* Live Pipeline Stage Progress Bar */}
        {callDetail && (
          <div className="border-b border-[#EAECF0] bg-[#FBFBFC]/60 px-4 py-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-1.5">
                {PIPELINE_STEPS.map((step, idx) => {
                  const done = !auditFailed && idx <= currentStepIdx;
                  const active = isInFlight && idx === currentStepIdx;
                  return (
                    <div key={step.key} className="flex items-center gap-1.5">
                      <span
                        className={`inline-flex items-center gap-1 rounded px-2 py-0.5 font-mono text-[10px] font-medium ${
                          active
                            ? "bg-[#EFF6FF] text-[#1E40AF] ring-1 ring-[#BFDBFE]"
                            : done
                            ? "bg-[#ECFDF5] text-[#065F46]"
                            : "bg-[#F1F3F6] text-[#667085]"
                        }`}
                      >
                        {active && <Loader2 className="h-2.5 w-2.5 animate-spin" />}
                        {step.label}
                      </span>
                      {idx < PIPELINE_STEPS.length - 1 && (
                        <span className="text-[10px] text-[#CBD5E1]">→</span>
                      )}
                    </div>
                  );
                })}
              </div>
              <span className="font-mono text-[10px] text-[#667085]">
                STT: {callDetail.transcription_status}
                {activeJob ? ` · Stage: ${activeJob.stage} (${activeJob.progress_pct.toFixed(0)}%)` : ""}
              </span>
            </div>

            {activeJob && (isInFlight || auditFailed) && (
              <div className="mt-2 rounded border border-[#E4E7EC] bg-white px-3 py-2">
                <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[11px] tabular-nums">
                  <span className="font-medium text-[#0F172A]">
                    {activeJob.stage === "FAILED"
                      ? `Failed during ${activeJob.error_stage ?? "processing"} (${activeJob.progress_pct.toFixed(0)}%)`
                      : `Stage: ${activeJob.stage} · ${activeJob.progress_pct.toFixed(0)}% complete`}
                  </span>
                  <div className="flex flex-wrap items-center gap-x-4 text-[#475467]">
                    <span>
                      Duration:{" "}
                      <strong className="text-[#0F172A]">
                        {formatClockDuration(activeJob.audio_duration_seconds ?? callDetail.duration_seconds)}
                      </strong>
                    </span>
                    <span>
                      Elapsed:{" "}
                      <strong className="text-[#0F172A]">
                        {formatClockDuration(
                          computeLiveElapsedSeconds(
                            activeJob.started_at ?? activeJob.queued_at,
                            activeJob.completed_at,
                            activeJob.elapsed_seconds,
                            nowMs
                          )
                        )}
                      </strong>
                    </span>
                    <span>
                      Remaining:{" "}
                      <strong className="text-[#0F172A]">
                        {activeJob.stage === "FAILED"
                          ? "Stopped"
                          : activeJob.estimated_remaining_seconds !== null
                          ? `~${formatClockDuration(activeJob.estimated_remaining_seconds)}`
                          : "Calculating estimate..."}
                      </strong>
                    </span>
                    {activeJob.estimated_completion_at && activeJob.stage !== "FAILED" && (
                      <span className="inline-flex items-center gap-1">
                        <Clock className="h-3 w-3 text-[#667085]" />
                        Est. Completion:{" "}
                        <strong className="text-[#0F172A]">
                          {formatLocalCompletionTime(activeJob.estimated_completion_at)}
                        </strong>
                      </span>
                    )}
                  </div>
                </div>
                <div className="mt-1.5 flex items-center gap-3">
                  <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-[#EAECF0]">
                    <div
                      className={`h-full rounded-full transition-all duration-300 ${
                        activeJob.stage === "FAILED" ? "bg-[#DC2626]" : "bg-[#2563EB]"
                      }`}
                      style={{ width: `${Math.max(0, Math.min(100, activeJob.progress_pct))}%` }}
                    />
                  </div>
                  <span className="font-mono text-[10px] text-[#667085] tabular-nums">
                    STT {activeJob.transcription_progress_pct.toFixed(0)}% (
                    {activeJob.processed_audio_seconds.toFixed(0)}s/
                    {(activeJob.audio_duration_seconds ?? 0).toFixed(0)}s) · Audit{" "}
                    {activeJob.audit_progress_pct.toFixed(0)}%
                  </span>
                </div>
              </div>
            )}
          </div>
        )}

        {/* Dual Score + Telemetry Strip (Never prints "0 violations" before audit completion) */}
        {callDetail && (
          <div className="grid grid-cols-2 divide-y divide-[#EAECF0] sm:grid-cols-6 sm:divide-x sm:divide-y-0">
            <div className="px-4 py-2.5">
              <div className="font-mono text-[10px] uppercase tracking-[0.06em] text-[#667085]">
                Fraud Score
              </div>
              <div className="mt-0.5 font-mono text-[16px] font-semibold text-[#0F172A] tabular-nums">
                {auditCompleted && auditDetail?.fraud_risk_score !== null && auditDetail?.fraud_risk_score !== undefined
                  ? `${auditDetail.fraud_risk_score.toFixed(1)} / 100`
                  : "--"}
              </div>
            </div>
            <div className="px-4 py-2.5">
              <div className="font-mono text-[10px] uppercase tracking-[0.06em] text-[#667085]">
                Policy Score
              </div>
              <div className="mt-0.5 font-mono text-[16px] font-semibold text-[#0F172A] tabular-nums">
                {auditCompleted && (auditDetail?.policy_violation_score ?? auditDetail?.risk_score) !== null && (auditDetail?.policy_violation_score ?? auditDetail?.risk_score) !== undefined
                  ? `${(auditDetail?.policy_violation_score ?? auditDetail?.risk_score ?? 0).toFixed(1)} / 100`
                  : "--"}
              </div>
            </div>
            <div className="px-4 py-2.5">
              <div className="font-mono text-[10px] uppercase tracking-[0.06em] text-[#667085]">
                Outcome
              </div>
              <div className="mt-1">
                {auditDetail?.compliance_outcome ? (
                  <StatusBadge value={auditDetail.compliance_outcome} />
                ) : (
                  <StatusBadge value={callDetail.status} />
                )}
              </div>
            </div>
            <div className="px-4 py-2.5">
              <div className="font-mono text-[10px] uppercase tracking-[0.06em] text-[#667085]">
                Findings
              </div>
              <div className="mt-0.5 font-mono text-[13px] font-semibold text-[#0F172A] tabular-nums">
                {auditCompleted
                  ? `${fraudFindings.length} fraud · ${auditDetail?.violations.length ?? 0} policy`
                  : "Pending"}
              </div>
            </div>
            <div className="px-4 py-2.5">
              <div className="font-mono text-[10px] uppercase tracking-[0.06em] text-[#667085]">
                STT Latency / RTF
              </div>
              <div className="mt-0.5 font-mono text-[12px] font-medium text-[#0F172A] tabular-nums">
                {callDetail.transcription_latency_ms !== null
                  ? `${callDetail.transcription_latency_ms.toFixed(0)}ms`
                  : callDetail.source_type === "audio"
                  ? "pending"
                  : "transcript"}{" "}
                {callDetail.real_time_factor !== null
                  ? `(${callDetail.real_time_factor.toFixed(2)}x)`
                  : ""}
              </div>
            </div>
            <div className="px-4 py-2.5">
              <div className="font-mono text-[10px] uppercase tracking-[0.06em] text-[#667085]">
                Whisper Model
              </div>
              <div className="mt-0.5 truncate font-mono text-[11px] font-medium text-[#344054]">
                {callDetail.transcription_model ??
                  (callDetail.source_type === "audio" ? "pending" : "n/a")}
              </div>
            </div>
          </div>
        )}

        {(callDetail?.transcription_error || auditDetail?.error_message) && (
          <div className="border-t border-[#FECACA] bg-[#FEF2F2] px-4 py-2 text-[12px] text-[#991B1B]">
            {callDetail?.transcription_error || auditDetail?.error_message}
          </div>
        )}

        {actionMsg && (
          <div className="border-t border-[#BFDBFE] bg-[#EFF6FF] px-4 py-2 text-[12px] text-[#1E40AF]">
            {actionMsg}
          </div>
        )}
      </section>

      {loading && !callDetail ? (
        <LoadingState label="Loading call transcript, audio waveform, and audit dossier..." />
      ) : error ? (
        <ErrorBanner message={error} onRetry={() => void loadCallBundle(activeCallId, false)} />
      ) : callDetail ? (
        <>
          {/* Zone 2: Custom Synchronized Audio Waveform Scrubber */}
          {callDetail.source_type === "audio" && (
            <>
              {audioError ? (
                <div className="rounded-md border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-[12px] text-[#991B1B]">
                  {audioError}
                </div>
              ) : audioUrl ? (
                <AudioWaveformTimeline
                  audioUrl={audioUrl}
                  filename={callDetail.audio_filename ?? "Audio Recording"}
                  durationHint={callDetail.duration_seconds}
                  lowQuality={callDetail.low_quality_audio}
                  violations={auditDetail?.violations ?? []}
                  fraudFindings={fraudFindings}
                  externalSeek={externalSeek}
                  onTimeChange={setPlaybackTime}
                />
              ) : (
                <div className="flex items-center gap-2 rounded-md border border-[#E4E7EC] bg-white px-4 py-3 text-[12px] text-[#667085]">
                  <Volume2 className="h-4 w-4" />
                  Decoding audio waveform...
                </div>
              )}
            </>
          )}

          {/* Zone 3: Synchronized Transcript + Fraud/Audit Verification Tabs */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
            {/* Timestamped Transcript */}
            <section className="overflow-hidden rounded-md border border-[#E4E7EC] bg-white lg:col-span-6">
              <div className="flex items-center justify-between border-b border-[#EAECF0] bg-[#FBFBFC] px-4 py-2.5">
                <div>
                  <h2 className="text-[13px] font-semibold text-[#0F172A]">
                    Synchronized Transcript
                  </h2>
                  <p className="text-[11px] text-[#667085]">
                    Click any segment timestamp to seek playback ({callDetail.segments.length}{" "}
                    segments)
                  </p>
                </div>
                {callDetail.mean_transcription_confidence !== null && (
                  <span className="font-mono text-[11px] text-[#475467] tabular-nums">
                    {(callDetail.mean_transcription_confidence * 100).toFixed(0)}% mean conf
                  </span>
                )}
              </div>

              {callDetail.segments.length === 0 ? (
                <div className="p-5">
                  <EmptyState
                    title={
                      isInFlight
                        ? "Transcription in progress..."
                        : "No transcript segments"
                    }
                    description={
                      isInFlight
                        ? "Faster-Whisper is processing audio on the backend worker pool. Segments will appear automatically upon completion."
                        : callDetail.transcription_error ??
                          "No speech segments were extracted (pending or silent recording)."
                    }
                  />
                </div>
              ) : (
                <div className="max-h-[540px] divide-y divide-[#EAECF0] overflow-y-auto">
                  {callDetail.segments.map((seg, idx) => {
                    const segViolations = violationsBySegment.get(idx) ?? [];
                    const segFraud = fraudBySegment.get(idx) ?? [];
                    const hasIssue = segViolations.length > 0 || segFraud.length > 0;
                    const isCurrentlyPlaying =
                      audioUrl !== null &&
                      playbackTime > 0 &&
                      seg.start_time !== null &&
                      seg.end_time !== null &&
                      playbackTime >= seg.start_time &&
                      playbackTime < seg.end_time;

                    const isSelectedSeg = selectedFinding?.segmentIndex === idx;

                    return (
                      <div
                        key={seg.id ?? idx}
                        ref={(el) => {
                          if (el) {
                            segmentRefs.current.set(idx, el);
                          } else {
                            segmentRefs.current.delete(idx);
                          }
                        }}
                        data-segment-index={idx}
                        className={`px-4 py-3 transition ${
                          isSelectedSeg
                            ? "border-l-4 border-l-[#2563EB] bg-[#EFF6FF] ring-1 ring-inset ring-[#93C5FD]"
                            : isCurrentlyPlaying
                            ? "border-l-2 border-l-[#2563EB] bg-[#EFF6FF]/70"
                            : hasIssue
                            ? "border-l-2 border-l-[#DC2626] bg-[#FEF2F2]/45"
                            : "hover:bg-[#F9FAFB]"
                        }`}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                          <div className="flex items-center gap-2">
                            <span className="rounded border border-[#E4E7EC] bg-[#F6F7F9] px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase text-[#344054]">
                              {seg.speaker}
                            </span>
                            {seg.start_time !== null && (
                              <button
                                type="button"
                                disabled={!audioUrl}
                                onClick={() => requestSeek(seg.start_time)}
                                className="font-mono font-medium text-[#2563EB] hover:underline disabled:cursor-default disabled:text-[#667085] disabled:no-underline tabular-nums"
                              >
                                {seg.start_time.toFixed(1)}s
                                {seg.end_time !== null ? ` – ${seg.end_time.toFixed(1)}s` : ""}
                              </button>
                            )}
                          </div>
                          {seg.confidence !== null && (
                            <span className="font-mono text-[10px] text-[#667085] tabular-nums">
                              {(seg.confidence * 100).toFixed(0)}% conf
                            </span>
                          )}
                        </div>
                        <p className="mt-1.5 text-[13px] leading-relaxed text-[#0F172A]">
                          {seg.text}
                        </p>
                        {hasIssue && (
                          <div className="mt-2 flex flex-wrap gap-1.5">
                            {segFraud.map((f) => (
                              <span
                                key={f.id}
                                className="inline-flex items-center gap-1 rounded border border-[#FDE68A] bg-[#FFFBEB] px-2 py-0.5 font-mono text-[10px] font-medium text-[#92400E]"
                              >
                                <AlertTriangle className="h-3 w-3 text-[#D97706]" />
                                FRAUD: {f.category}
                              </span>
                            ))}
                            {segViolations.map((v) => (
                              <span
                                key={v.id}
                                className="inline-flex items-center gap-1 rounded border border-[#FECACA] bg-[#FEF2F2] px-2 py-0.5 font-mono text-[10px] font-medium text-[#991B1B]"
                              >
                                <ShieldAlert className="h-3 w-3 text-[#DC2626]" />
                                {v.policy_code} · {v.severity}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </section>

            {/* Right Tabbed Verification Workbench */}
            <section className="overflow-hidden rounded-md border border-[#E4E7EC] bg-white lg:col-span-6">
              {!auditDetail || auditDetail.status in { PENDING: 1, PROCESSING: 1 } ? (
                <div className="p-6">
                  <EmptyState
                    title={
                      isInFlight
                        ? "Audit analysis running..."
                        : auditDetail?.status === "FAILED"
                        ? "Audit pipeline halted"
                        : "No audit run available"
                    }
                    description={
                      isInFlight
                        ? "Evaluating transcript with Gemini, Fraud Detection Engine, and 7 safety invariants. Results will appear automatically."
                        : auditDetail?.error_message ??
                          "Click Run Audit to execute Faster-Whisper, fraud detection, and deterministic invariant verification."
                    }
                  />
                </div>
              ) : (
                <Tabs.Root defaultValue="invariants" className="flex h-full flex-col">
                  <div className="border-b border-[#EAECF0] bg-[#FBFBFC] px-4 pt-2.5">
                    <Tabs.List
                      aria-label="Audit verification sections"
                      className="flex flex-wrap items-center gap-4 text-[12px]"
                    >
                      <Tabs.Trigger
                        value="invariants"
                        className="border-b-2 border-transparent pb-2.5 font-medium text-[#667085] transition hover:text-[#0F172A] data-[state=active]:border-[#0F172A] data-[state=active]:text-[#0F172A]"
                      >
                        7 Invariants ({auditDetail.invariant_results.length})
                      </Tabs.Trigger>
                      <Tabs.Trigger
                        value="fraud"
                        className="border-b-2 border-transparent pb-2.5 font-medium text-[#667085] transition hover:text-[#0F172A] data-[state=active]:border-[#0F172A] data-[state=active]:text-[#0F172A]"
                      >
                        Fraud Findings ({fraudFindings.length})
                      </Tabs.Trigger>
                      <Tabs.Trigger
                        value="violations"
                        className="border-b-2 border-transparent pb-2.5 font-medium text-[#667085] transition hover:text-[#0F172A] data-[state=active]:border-[#0F172A] data-[state=active]:text-[#0F172A]"
                      >
                        Violations ({auditDetail.violations.length})
                      </Tabs.Trigger>
                      <Tabs.Trigger
                        value="evidence"
                        className="border-b-2 border-transparent pb-2.5 font-medium text-[#667085] transition hover:text-[#0F172A] data-[state=active]:border-[#0F172A] data-[state=active]:text-[#0F172A]"
                      >
                        Evidence Hashes ({auditDetail.evidence_records.length})
                      </Tabs.Trigger>
                    </Tabs.List>
                  </div>

                  {auditDetail.summary && (
                    <div className="border-b border-[#EAECF0] bg-[#F6F7F9]/70 px-4 py-2.5 text-[12px] text-[#344054]">
                      {auditDetail.summary}
                    </div>
                  )}

                  {selectedFinding?.notice && (
                    <div className="border-b border-[#FDE68A] bg-[#FFFBEB] px-4 py-2 text-[11px] text-[#92400E]">
                      {selectedFinding.notice}
                    </div>
                  )}

                  <Tabs.Content
                    value="invariants"
                    className="max-h-[470px] divide-y divide-[#EAECF0] overflow-y-auto focus:outline-none"
                  >
                    {auditDetail.invariant_results.map((inv) => {
                      const isPass = inv.status === "PASS";
                      const isFail = inv.status === "FAIL";
                      return (
                        <div key={inv.id} className="px-4 py-3">
                          <div className="flex items-start justify-between gap-2">
                            <div className="flex flex-wrap items-center gap-2">
                              {isPass ? (
                                <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-[#059669]" />
                              ) : isFail ? (
                                <ShieldAlert className="h-3.5 w-3.5 shrink-0 text-[#DC2626]" />
                              ) : (
                                <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-[#D97706]" />
                              )}
                              <span className="font-mono text-[11px] font-medium text-[#667085]">
                                {inv.invariant_id}
                              </span>
                              <span className="text-[12px] font-semibold text-[#0F172A]">
                                {inv.name}
                              </span>
                              {inv.critical && (
                                <span className="rounded border border-[#FECACA] bg-[#FEF2F2] px-1.5 py-0.5 font-mono text-[9px] font-semibold uppercase text-[#991B1B]">
                                  CRITICAL
                                </span>
                              )}
                            </div>
                            <StatusBadge value={inv.status} />
                          </div>
                          <p className="mt-1 pl-5 text-[12px] text-[#475467]">
                            {inv.rationale}
                          </p>
                        </div>
                      );
                    })}
                  </Tabs.Content>

                  <Tabs.Content
                    value="fraud"
                    className="max-h-[470px] divide-y divide-[#EAECF0] overflow-y-auto focus:outline-none"
                  >
                    {fraudFindings.length === 0 ? (
                      <div className="p-6">
                        <EmptyState
                          title="Zero fraud indicators detected"
                          description="No bank impersonation, OTP harvesting, safe-account scams, or coercion signals matched verified speech."
                        />
                      </div>
                    ) : (
                      fraudFindings.map((f) => {
                        const isSelected = selectedFinding?.id === f.id;
                        return (
                          <div
                            key={f.id}
                            role="button"
                            tabIndex={0}
                            onClick={() =>
                              handleNavigateFinding({
                                id: f.id,
                                quote: f.evidence_quote,
                                timestampSeconds: f.start_time,
                              })
                            }
                            onKeyDown={(e) => {
                              if (e.key === "Enter" || e.key === " ") {
                                e.preventDefault();
                                handleNavigateFinding({
                                  id: f.id,
                                  quote: f.evidence_quote,
                                  timestampSeconds: f.start_time,
                                });
                              }
                            }}
                            className={`cursor-pointer space-y-2 px-4 py-3 text-left transition focus:outline-none focus:ring-2 focus:ring-inset focus:ring-[#2563EB] ${
                              isSelected ? "bg-[#EFF6FF]/75" : "hover:bg-[#F9FAFB]"
                            }`}
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div className="flex flex-wrap items-center gap-1.5">
                                <StatusBadge value={f.severity} />
                                <span className="font-mono text-[11px] font-semibold text-[#0F172A]">
                                  {f.category}
                                </span>
                                <span className="font-mono text-[10px] text-[#667085]">
                                  [{f.detection_method}] · speaker={f.speaker} · {f.related_policy_or_invariant}
                                </span>
                              </div>
                              <div className="flex items-center gap-2">
                                <span className="font-mono text-[11px] text-[#475467] tabular-nums">
                                  conf {(f.confidence * 100).toFixed(0)}% · {f.confidence_source}
                                </span>
                                {audioUrl && f.start_time !== null ? (
                                  <button
                                    type="button"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      handleNavigateFinding({
                                        id: f.id,
                                        quote: f.evidence_quote,
                                        timestampSeconds: f.start_time,
                                      });
                                    }}
                                    className="inline-flex items-center gap-1 rounded border border-[#E4E7EC] bg-white px-2 py-0.5 font-mono text-[10px] font-medium text-[#2563EB] hover:bg-[#F9FAFB]"
                                  >
                                    <Play className="h-2.5 w-2.5" />
                                    T+{f.start_time.toFixed(1)}s
                                  </button>
                                ) : (
                                  <span className="font-mono text-[10px] text-[#98A2B3]">
                                    {f.start_time !== null ? `T+${f.start_time.toFixed(1)}s` : "No timestamp"}
                                  </span>
                                )}
                              </div>
                            </div>
                            <blockquote className="rounded border border-[#FDE68A] bg-[#FFFBEB]/60 px-2.5 py-2 font-mono text-[11px] text-[#78350F]">
                              &ldquo;{f.evidence_quote}&rdquo;
                            </blockquote>
                            <p className="text-[12px] text-[#0F172A]">{f.explanation}</p>
                            <p className="text-[11px] text-[#475467]">
                              Recommended: {f.recommended_action}
                            </p>
                          </div>
                        );
                      })
                    )}
                  </Tabs.Content>

                  <Tabs.Content
                    value="violations"
                    className="max-h-[470px] divide-y divide-[#EAECF0] overflow-y-auto focus:outline-none"
                  >
                    {auditDetail.violations.length === 0 ? (
                      <div className="p-6">
                        <EmptyState
                          title="Zero policy violations"
                          description="No rule engine, invariant, or Gemini violations flagged."
                        />
                      </div>
                    ) : (
                      auditDetail.violations.map((v) => {
                        const isSelected = selectedFinding?.id === v.id;
                        return (
                          <div
                            key={v.id}
                            role="button"
                            tabIndex={0}
                            onClick={() =>
                              handleNavigateFinding({
                                id: v.id,
                                quote: v.evidence_quote,
                                timestampSeconds: v.timestamp_seconds,
                              })
                            }
                            onKeyDown={(e) => {
                              if (e.key === "Enter" || e.key === " ") {
                                e.preventDefault();
                                handleNavigateFinding({
                                  id: v.id,
                                  quote: v.evidence_quote,
                                  timestampSeconds: v.timestamp_seconds,
                                });
                              }
                            }}
                            className={`cursor-pointer space-y-2 px-4 py-3 text-left transition focus:outline-none focus:ring-2 focus:ring-inset focus:ring-[#2563EB] ${
                              isSelected ? "bg-[#EFF6FF]/75" : "hover:bg-[#F9FAFB]"
                            }`}
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div className="flex items-center gap-1.5">
                                <StatusBadge value={v.severity} />
                                <span className="font-mono text-[11px] font-semibold text-[#0F172A]">
                                  {v.policy_code}
                                </span>
                                <span className="text-[11px] text-[#667085]">
                                  via {v.source}
                                </span>
                              </div>
                              <div className="flex items-center gap-2">
                                <span className="font-mono text-[11px] text-[#475467] tabular-nums">
                                  conf {(v.heuristic_confidence * 100).toFixed(0)}% ·{" "}
                                  {v.confidence_source}
                                </span>
                                {audioUrl && v.timestamp_seconds !== null ? (
                                  <button
                                    type="button"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      handleNavigateFinding({
                                        id: v.id,
                                        quote: v.evidence_quote,
                                        timestampSeconds: v.timestamp_seconds,
                                      });
                                    }}
                                    className="inline-flex items-center gap-1 rounded border border-[#E4E7EC] bg-white px-2 py-0.5 font-mono text-[10px] font-medium text-[#2563EB] hover:bg-[#F9FAFB]"
                                  >
                                    <Play className="h-2.5 w-2.5" />
                                    T+{v.timestamp_seconds.toFixed(1)}s
                                  </button>
                                ) : (
                                  <span className="font-mono text-[10px] text-[#98A2B3]">
                                    {v.timestamp_seconds !== null ? `T+${v.timestamp_seconds.toFixed(1)}s` : "No timestamp"}
                                  </span>
                                )}
                              </div>
                            </div>
                            <blockquote className="rounded border border-[#FECACA] bg-[#FEF2F2]/60 px-2.5 py-2 font-mono text-[11px] text-[#7F1D1D]">
                              &ldquo;{v.evidence_quote}&rdquo;
                            </blockquote>
                            <p className="text-[12px] text-[#344054]">{v.explanation}</p>
                          </div>
                        );
                      })
                    )}
                  </Tabs.Content>

                  <Tabs.Content
                    value="evidence"
                    className="max-h-[470px] divide-y divide-[#EAECF0] overflow-y-auto focus:outline-none"
                  >
                    {auditDetail.evidence_records.length === 0 ? (
                      <div className="p-6">
                        <EmptyState
                          title="No evidence records"
                          description="Verified quote hashes populate when evidence maps to transcript lines."
                        />
                      </div>
                    ) : (
                      auditDetail.evidence_records.map((rec) => (
                        <div
                          key={rec.id}
                          role="button"
                          tabIndex={0}
                          onClick={() =>
                            handleNavigateFinding({
                              id: rec.id,
                              quote: rec.quote,
                              timestampSeconds: rec.start_time,
                              explicitSegmentIndex: rec.segment_index,
                            })
                          }
                          onKeyDown={(e) => {
                            if (e.key === "Enter" || e.key === " ") {
                              e.preventDefault();
                              handleNavigateFinding({
                                id: rec.id,
                                quote: rec.quote,
                                timestampSeconds: rec.start_time,
                                explicitSegmentIndex: rec.segment_index,
                              });
                            }
                          }}
                          className={`cursor-pointer space-y-1.5 px-4 py-3 text-left transition focus:outline-none focus:ring-2 focus:ring-inset focus:ring-[#2563EB] ${
                            selectedFinding?.id === rec.id ? "bg-[#EFF6FF]/75" : "hover:bg-[#F9FAFB]"
                          }`}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex items-center gap-2">
                              <Hash className="h-3.5 w-3.5 text-[#667085]" />
                              <span className="font-mono text-[11px] text-[#344054] tabular-nums">
                                seg={rec.segment_index ?? "?"}
                                {rec.start_time !== null
                                  ? ` · ${rec.start_time.toFixed(1)}s–${(
                                      rec.end_time ?? rec.start_time
                                    ).toFixed(1)}s`
                                  : ""}
                              </span>
                            </div>
                            <StatusBadge
                              value={rec.verified_in_transcript ? "PASS" : "UNKNOWN"}
                              label={
                                rec.verified_in_transcript
                                  ? "Verified Quote"
                                  : "Unverified"
                              }
                            />
                          </div>
                          <p className="font-mono text-[11px] text-[#0F172A]">
                            &ldquo;{rec.quote}&rdquo;
                          </p>
                          <div className="truncate font-mono text-[10px] text-[#667085]">
                            sha256: {rec.evidence_hash}
                          </div>
                        </div>
                      ))
                    )}
                  </Tabs.Content>
                </Tabs.Root>
              )}
            </section>
          </div>
        </>
      ) : null}
    </div>
  );
}

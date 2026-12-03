import { useEffect, useRef, useState } from "react";
import {
  CheckCircle2,
  Clock,
  FileAudio,
  Hash,
  Loader2,
  Play,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import { apiClient, ApiError } from "../services/api";
import { StatusBadge } from "../components/StatusBadge";
import { EmptyState, ErrorBanner, LoadingState } from "../components/StateViews";
import type { AuditRunDetail, CallDetail, CallSummary } from "../types/api";

interface CallInspectorPageProps {
  selectedCallId: string | null;
  calls: CallSummary[];
  onSelectCall: (callId: string) => void;
  onDataChanged: () => void;
}

export function CallInspectorPage({
  selectedCallId,
  calls,
  onSelectCall,
  onDataChanged,
}: CallInspectorPageProps) {
  const [call, setCall] = useState<CallDetail | null>(null);
  const [audit, setAudit] = useState<AuditRunDetail | null>(null);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [runningAudit, setRunningAudit] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  const activeCallId = selectedCallId ?? calls[0]?.id ?? null;

  const loadInspection = async (cid: string) => {
    setLoading(true);
    setError(null);
    try {
      const detail = await apiClient.getCall(cid);
      setCall(detail);

      const latestRun = detail.audit_runs[0];
      if (latestRun) {
        const fullAudit = await apiClient.getAudit(latestRun.id);
        setAudit(fullAudit);
      } else {
        setAudit(null);
      }

      if (detail.source_type === "audio" || detail.source_type === "hybrid") {
        try {
          const blobUrl = await apiClient.fetchCallAudioBlobUrl(cid);
          setAudioUrl((prev) => {
            if (prev) URL.revokeObjectURL(prev);
            return blobUrl;
          });
        } catch {
          setAudioUrl(null);
        }
      } else {
        setAudioUrl((prev) => {
          if (prev) URL.revokeObjectURL(prev);
          return null;
        });
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to load call inspection.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (activeCallId) {
      void loadInspection(activeCallId);
    } else {
      setCall(null);
      setAudit(null);
    }
    return () => {
      setAudioUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return null;
      });
    };
  }, [activeCallId]);

  const handleRunAudit = async () => {
    if (!activeCallId) return;
    setRunningAudit(true);
    setError(null);
    try {
      await apiClient.triggerAudit(activeCallId, false);
      await loadInspection(activeCallId);
      onDataChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to run audit.");
    } finally {
      setRunningAudit(false);
    }
  };

  const seekAudio = (seconds: number | null) => {
    if (seconds === null || !audioRef.current) return;
    audioRef.current.currentTime = seconds;
    void audioRef.current.play();
  };

  if (calls.length === 0 && !activeCallId) {
    return (
      <EmptyState
        title="No calls available to inspect"
        description="Ingest an audio file or transcript first, then open it here to inspect timestamped segments, invariants, and evidence."
      />
    );
  }

  const flaggedSegmentIndices = new Set<number>();
  if (audit) {
    for (const ev of audit.evidence_records) {
      if (ev.segment_index !== null && ev.verified_in_transcript) {
        flaggedSegmentIndices.add(ev.segment_index);
      }
    }
  }

  return (
    <div className="space-y-5">
      {/* Call Selector Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800/80 bg-[#0D1322] p-4">
        <div className="flex flex-wrap items-center gap-3">
          <label className="text-xs font-medium text-slate-400">Inspect Call:</label>
          <select
            value={activeCallId ?? ""}
            onChange={(e) => onSelectCall(e.target.value)}
            className="min-w-[260px] rounded-lg border border-slate-700 bg-[#070B14] px-3 py-1.5 font-mono text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
          >
            {calls.map((c) => (
              <option key={c.id} value={c.id}>
                {c.id} · {c.source_type} · {c.status}
              </option>
            ))}
          </select>
        </div>

        {activeCallId && (
          <button
            disabled={runningAudit}
            onClick={handleRunAudit}
            className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50"
          >
            {runningAudit ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Play className="h-3.5 w-3.5" />
            )}
            {audit ? "Re-Run Audit" : "Run Audit"}
          </button>
        )}
      </div>

      {error && <ErrorBanner message={error} onRetry={() => activeCallId && loadInspection(activeCallId)} />}
      {loading && <LoadingState label="Loading call transcript and audit report..." />}

      {call && !loading && (
        <>
          {/* Audio Player + Metadata */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            <div className="rounded-xl border border-slate-800/80 bg-[#0D1322] p-4 lg:col-span-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <FileAudio className="h-4 w-4 text-sky-400" />
                  <h3 className="text-sm font-semibold text-slate-100">
                    {call.audio_filename ?? "Transcript-First Call"}
                  </h3>
                </div>
                <div className="flex items-center gap-2">
                  <StatusBadge value={call.status} />
                  <StatusBadge value={call.transcription_status} />
                </div>
              </div>

              <div className="mt-3 grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
                <div>
                  <span className="text-slate-500">Agent ID</span>
                  <div className="font-mono text-slate-200">{call.agent_id ?? "—"}</div>
                </div>
                <div>
                  <span className="text-slate-500">Duration</span>
                  <div className="tabular-nums text-slate-200">
                    {call.duration_seconds !== null ? `${call.duration_seconds.toFixed(2)}s` : "—"}
                  </div>
                </div>
                <div>
                  <span className="text-slate-500">Whisper Model</span>
                  <div className="truncate font-mono text-[11px] text-slate-300">
                    {call.transcription_model ?? "N/A"}
                  </div>
                </div>
                <div>
                  <span className="text-slate-500">RTF / Confidence</span>
                  <div className="tabular-nums text-slate-200">
                    {call.real_time_factor !== null ? `${call.real_time_factor.toFixed(3)}x` : "—"}{" "}
                    {call.mean_transcription_confidence !== null
                      ? `(${(call.mean_transcription_confidence * 100).toFixed(1)}%)`
                      : ""}
                  </div>
                </div>
              </div>

              {audioUrl && (
                <div className="mt-4 rounded-lg border border-slate-800 bg-[#070B14] p-3">
                  <audio ref={audioRef} controls src={audioUrl} className="w-full" />
                  <p className="mt-1.5 text-[11px] text-slate-500">
                    Click any timestamped transcript segment below to jump playback directly to that moment.
                  </p>
                </div>
              )}
            </div>

            {/* Risk Score Summary */}
            <div className="rounded-xl border border-slate-800/80 bg-[#0D1322] p-4">
              <h3 className="text-sm font-semibold text-slate-100">Audit &amp; Risk Outcome</h3>
              {!audit ? (
                <div className="mt-6 text-xs text-slate-400">
                  This call has not been audited yet. Click &ldquo;Run Audit&rdquo; above to verify invariants.
                </div>
              ) : (
                <div className="mt-3 space-y-3">
                  <div className="flex items-baseline justify-between">
                    <span className="text-3xl font-bold text-slate-100 tabular-nums">
                      {audit.risk_score !== null ? audit.risk_score.toFixed(1) : "—"}
                      <span className="text-sm font-normal text-slate-400"> / 100</span>
                    </span>
                    <StatusBadge value={audit.compliance_outcome ?? audit.status} size="md" />
                  </div>
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <StatusBadge value={audit.risk_level ?? "Low"} />
                    {audit.escalation_required && (
                      <span className="inline-flex items-center gap-1 rounded-md border border-rose-500/40 bg-rose-500/15 px-2 py-0.5 text-[11px] text-rose-300">
                        <ShieldAlert className="h-3 w-3" />
                        Escalation Required
                      </span>
                    )}
                  </div>
                  <p className="text-xs leading-relaxed text-slate-300">{audit.summary}</p>
                </div>
              )}
            </div>
          </div>

          {/* Deterministic Invariant Matrix */}
          {audit && audit.invariant_results.length > 0 && (
            <div className="rounded-xl border border-slate-800/80 bg-[#0D1322] p-4">
              <div className="mb-3 flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-sky-400" />
                <h3 className="text-sm font-semibold text-slate-100">
                  Deterministic Safety Invariants (INV-001 to INV-007)
                </h3>
              </div>
              <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
                {audit.invariant_results.map((inv) => (
                  <div
                    key={inv.invariant_id}
                    className="rounded-lg border border-slate-800 bg-[#070B14] p-3"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-semibold text-slate-200">
                        {inv.invariant_id} · {inv.name}
                      </span>
                      <StatusBadge value={inv.status} />
                    </div>
                    <p className="mt-1.5 text-xs text-slate-400">{inv.rationale}</p>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Timestamped Transcript + Findings */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="rounded-xl border border-slate-800/80 bg-[#0D1322] p-4">
              <h3 className="mb-3 text-sm font-semibold text-slate-100">
                Timestamped Transcript ({call.segments.length} segments)
              </h3>
              {call.segments.length === 0 ? (
                <p className="py-6 text-xs text-slate-500">
                  No transcript segments available for this call.
                </p>
              ) : (
                <div className="max-h-[420px] space-y-2.5 overflow-y-auto pr-1">
                  {call.segments.map((seg) => {
                    const isFlagged = flaggedSegmentIndices.has(seg.segment_index);
                    return (
                      <div
                        key={seg.id}
                        onClick={() => seekAudio(seg.start_time)}
                        className={`rounded-lg border p-3 transition ${
                          audioUrl ? "cursor-pointer" : ""
                        } ${
                          isFlagged
                            ? "border-rose-500/40 bg-rose-950/20"
                            : "border-slate-800 bg-[#070B14] hover:border-slate-700"
                        }`}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                          <div className="flex items-center gap-2">
                            <span className="font-mono text-slate-500">#{seg.segment_index}</span>
                            <span
                              className={`rounded px-1.5 py-0.5 font-medium capitalize ${
                                seg.speaker === "agent"
                                  ? "bg-sky-500/15 text-sky-300"
                                  : seg.speaker === "customer"
                                  ? "bg-emerald-500/15 text-emerald-300"
                                  : "bg-slate-800 text-slate-300"
                              }`}
                            >
                              {seg.speaker}
                            </span>
                            {seg.confidence !== null && (
                              <span className="text-slate-500 tabular-nums">
                                ASR {(seg.confidence * 100).toFixed(0)}%
                              </span>
                            )}
                          </div>
                          {seg.start_time !== null && (
                            <span className="inline-flex items-center gap-1 font-mono text-sky-300">
                              <Clock className="h-3 w-3" />
                              {seg.start_time.toFixed(2)}s
                              {seg.end_time !== null ? ` – ${seg.end_time.toFixed(2)}s` : ""}
                            </span>
                          )}
                        </div>
                        <p className="mt-1.5 text-xs leading-relaxed text-slate-200">{seg.text}</p>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Violations & Evidence Hashes */}
            <div className="rounded-xl border border-slate-800/80 bg-[#0D1322] p-4">
              <h3 className="mb-3 text-sm font-semibold text-slate-100">
                Violations &amp; Traceable Evidence
              </h3>
              {!audit ? (
                <p className="py-6 text-xs text-slate-500">Run an audit to view findings.</p>
              ) : audit.violations.length === 0 && audit.evidence_records.length === 0 ? (
                <div className="flex items-center gap-2 py-6 text-xs text-emerald-300">
                  <CheckCircle2 className="h-4 w-4" />
                  Zero safety violations detected.
                </div>
              ) : (
                <div className="max-h-[420px] space-y-3 overflow-y-auto pr-1">
                  {audit.violations.map((v) => (
                    <div
                      key={v.id}
                      className="rounded-lg border border-rose-500/30 bg-[#070B14] p-3"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <StatusBadge value={v.severity} />
                          <span className="font-mono text-xs text-slate-200">{v.policy_code}</span>
                          <span className="text-[11px] text-slate-400">{v.category}</span>
                        </div>
                        {v.timestamp_seconds !== null && (
                          <button
                            onClick={() => seekAudio(v.timestamp_seconds)}
                            className="font-mono text-[11px] text-sky-300 hover:underline"
                          >
                            @{v.timestamp_seconds.toFixed(2)}s
                          </button>
                        )}
                      </div>
                      <p className="mt-1.5 text-xs text-slate-200">{v.explanation}</p>
                      <p className="mt-1 font-mono text-[11px] text-rose-200">
                        &ldquo;{v.evidence_quote}&rdquo;
                      </p>
                      <div className="mt-1.5 text-[10px] text-slate-500">
                        {v.confidence_source} conf: {v.heuristic_confidence.toFixed(2)} · action:{" "}
                        {v.recommended_action}
                      </div>
                    </div>
                  ))}

                  {audit.evidence_records.map((ev) => (
                    <div
                      key={ev.id}
                      className="rounded-lg border border-slate-800 bg-[#070B14] p-2.5 text-[11px]"
                    >
                      <div className="flex items-center justify-between text-slate-400">
                        <span className="inline-flex items-center gap-1 font-mono">
                          <Hash className="h-3 w-3 text-sky-400" />
                          {ev.evidence_hash.slice(0, 16)}...
                        </span>
                        <StatusBadge value={ev.verified_in_transcript ? "PASS" : "REQUIRES_REVIEW"} />
                      </div>
                      <p className="mt-1 text-slate-300">&ldquo;{ev.quote}&rdquo;</p>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

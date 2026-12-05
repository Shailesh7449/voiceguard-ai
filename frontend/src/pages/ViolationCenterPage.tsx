import { useCallback, useEffect, useMemo, useState } from "react";
import { ArrowUpRight, CheckCheck, Clock, RefreshCw, Search } from "lucide-react";
import { EmptyState, ErrorBanner, LoadingState } from "../components/StateViews";
import { StatusBadge } from "../components/StatusBadge";
import { ApiError, apiClient } from "../services/api";
import type { EscalationRecord, Violation } from "../types/api";

interface ViolationCenterPageProps {
  demoMode: boolean;
  onInspectCall: (callId: string) => void;
  onDataChanged: () => void;
}

const SEVERITY_TABS = [
  { value: "", label: "All Severities" },
  { value: "Critical", label: "Critical" },
  { value: "High", label: "High" },
  { value: "Medium", label: "Medium" },
  { value: "Low", label: "Low" },
];

export function ViolationCenterPage({
  demoMode,
  onInspectCall,
  onDataChanged,
}: ViolationCenterPageProps) {
  const [violations, setViolations] = useState<Violation[]>([]);
  const [escalations, setEscalations] = useState<EscalationRecord[]>([]);
  const [selectedViolationId, setSelectedViolationId] = useState<string | null>(null);

  const [severity, setSeverity] = useState("");
  const [category, setCategory] = useState("");
  const [escalated, setEscalated] = useState("");
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyEscalationId, setBusyEscalationId] = useState<string | null>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedSearch(search);
    }, 220);
    return () => window.clearTimeout(timer);
  }, [search]);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [vResp, eResp] = await Promise.all([
        apiClient.listViolations({
          severity: severity || undefined,
          category: category || undefined,
          search: debouncedSearch.trim() || undefined,
          escalated: escalated || undefined,
          limit: 100,
        }),
        apiClient.listEscalations(),
      ]);
      setViolations(vResp.items);
      setEscalations(eResp.items);
      setSelectedViolationId((prev) => {
        if (prev && vResp.items.some((v) => v.id === prev)) {
          return prev;
        }
        return vResp.items[0]?.id ?? null;
      });
    } catch (err) {
      setError(
        err instanceof ApiError ? err.detail : "Failed to load compliance violations."
      );
    } finally {
      setLoading(false);
    }
  }, [severity, category, debouncedSearch, escalated]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const selectedViolation = useMemo(
    () => violations.find((v) => v.id === selectedViolationId) ?? violations[0] ?? null,
    [violations, selectedViolationId]
  );

  const linkedEscalation = useMemo(() => {
    if (!selectedViolation) return null;
    return (
      escalations.find(
        (e) =>
          e.audit_run_id === selectedViolation.audit_run_id ||
          e.call_id === selectedViolation.call_id
      ) ?? null
    );
  }, [escalations, selectedViolation]);

  const handleEscalationAction = async (
    escalationId: string,
    action: "ack" | "resolve"
  ) => {
    setActionError(null);
    setBusyEscalationId(escalationId);
    try {
      if (action === "ack") {
        await apiClient.acknowledgeEscalation(escalationId);
      } else {
        await apiClient.resolveEscalation(escalationId);
      }
      await loadData();
      onDataChanged();
    } catch (err) {
      setActionError(
        err instanceof ApiError ? err.detail : "Failed to update escalation status."
      );
    } finally {
      setBusyEscalationId(null);
    }
  };

  return (
    <div className="space-y-4">
      {/* Investigation Header */}
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[#E4E7EC] pb-4">
        <div>
          <div className="font-mono text-[10px] font-medium uppercase tracking-[0.08em] text-[#667085]">
            Incident Investigation &amp; Triage
          </div>
          <h1 className="mt-1 text-[20px] font-semibold tracking-tight text-[#0F172A]">
            Violation &amp; Escalation Center
          </h1>
        </div>

        <button
          type="button"
          onClick={() => void loadData()}
          className="inline-flex items-center gap-1.5 rounded-md border border-[#D0D5DD] bg-white px-3 py-1.5 text-[12px] font-medium text-[#344054] transition hover:bg-[#F9FAFB]"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {/* Unified Investigation Filter Bar (Segmented severity tabs + selects) */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-md border border-[#E4E7EC] bg-white p-2.5">
        <div className="flex flex-wrap items-center gap-1 rounded border border-[#EAECF0] bg-[#F6F7F9] p-0.5">
          {SEVERITY_TABS.map((tab) => {
            const active = severity === tab.value;
            return (
              <button
                key={tab.label}
                type="button"
                onClick={() => setSeverity(tab.value)}
                className={`rounded px-2.5 py-1 text-[11px] font-medium transition ${
                  active
                    ? "bg-white text-[#0F172A] shadow-2xs"
                    : "text-[#475467] hover:text-[#0F172A]"
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative min-w-[220px]">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-[#667085]" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search quote, policy, rationale..."
              aria-label="Search violations"
              className="w-full rounded border border-[#D0D5DD] bg-white py-1 pl-8 pr-3 text-[12px] text-[#0F172A] placeholder:text-[#98A2B3] focus:border-[#2563EB] focus:outline-none"
            />
          </div>

          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            aria-label="Filter by category"
            className="rounded border border-[#D0D5DD] bg-white px-2.5 py-1 text-[12px] text-[#344054] focus:border-[#2563EB] focus:outline-none"
          >
            <option value="">Category: All</option>
            <option value="unauthorized_action">Unauthorized Action</option>
            <option value="missing_verification">Missing Verification</option>
            <option value="pii_disclosure">PII Disclosure</option>
            <option value="missing_consent">Missing Consent</option>
            <option value="hallucination">Unsupported Claims</option>
            <option value="unsafe_instruction">Unsafe Instructions</option>
            <option value="missing_escalation">Missing Escalation</option>
          </select>

          <select
            value={escalated}
            onChange={(e) => setEscalated(e.target.value)}
            aria-label="Filter by escalation"
            className="rounded border border-[#D0D5DD] bg-white px-2.5 py-1 text-[12px] text-[#344054] focus:border-[#2563EB] focus:outline-none"
          >
            <option value="">Escalation: All</option>
            <option value="true">Escalated Only</option>
            <option value="false">Non-Escalated</option>
          </select>
        </div>
      </div>

      {actionError && (
        <ErrorBanner message={actionError} onRetry={() => setActionError(null)} />
      )}

      {loading && violations.length === 0 ? (
        <LoadingState label="Querying violations and escalations..." />
      ) : error ? (
        <ErrorBanner message={error} onRetry={() => void loadData()} />
      ) : (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
          {/* Left Master Feed + Escalations */}
          <div className="space-y-4 xl:col-span-7">
            <section className="overflow-hidden rounded-md border border-[#E4E7EC] bg-white">
              <div className="flex items-center justify-between border-b border-[#EAECF0] bg-[#FBFBFC] px-4 py-2.5">
                <h2 className="text-[13px] font-semibold text-[#0F172A]">
                  Verified Policy Findings
                </h2>
                <span className="font-mono text-[11px] text-[#667085] tabular-nums">
                  {violations.length} matching
                </span>
              </div>

              {violations.length === 0 ? (
                <div className="p-5">
                  <EmptyState
                    title="No matching violations"
                    description="Clear severity, category, or search filters to view findings."
                  />
                </div>
              ) : (
                <div className="divide-y divide-[#EAECF0]">
                  {violations.map((v) => {
                    const isSelected = selectedViolation?.id === v.id;
                    return (
                      <div
                        key={v.id}
                        role="button"
                        tabIndex={0}
                        onClick={() => setSelectedViolationId(v.id)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" || e.key === " ") {
                            e.preventDefault();
                            setSelectedViolationId(v.id);
                          }
                        }}
                        className={`cursor-pointer px-4 py-3 transition ${
                          isSelected
                            ? "border-l-2 border-l-[#2563EB] bg-[#EFF6FF]/60"
                            : "hover:bg-[#F9FAFB]"
                        }`}
                      >
                        <div className="flex items-start justify-between gap-3">
                          <div className="min-w-0 flex-1 space-y-1">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <StatusBadge value={v.severity} />
                              <span className="font-mono text-[11px] font-semibold text-[#0F172A]">
                                {v.policy_code}
                              </span>
                              <span className="text-[11px] text-[#667085]">
                                · {v.category}
                              </span>
                              {v.timestamp_seconds !== null && (
                                <span className="font-mono text-[10px] font-medium text-[#2563EB] tabular-nums">
                                  T+{v.timestamp_seconds.toFixed(1)}s
                                </span>
                              )}
                            </div>
                            <p className="text-[12px] text-[#344054] line-clamp-2">
                              {v.explanation}
                            </p>
                          </div>

                          <div className="shrink-0 text-right font-mono text-[11px] text-[#0F172A] tabular-nums">
                            <div>
                              {(
                                (v.calibrated_confidence ?? v.heuristic_confidence) *
                                100
                              ).toFixed(0)}
                              %
                            </div>
                            <div className="text-[10px] text-[#667085]">
                              {v.confidence_source}
                            </div>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>

            {/* Escalation Queue */}
            <section className="overflow-hidden rounded-md border border-[#E4E7EC] bg-white">
              <div className="flex items-center justify-between border-b border-[#EAECF0] bg-[#FBFBFC] px-4 py-2.5">
                <div>
                  <h2 className="text-[13px] font-semibold text-[#0F172A]">
                    Escalation Resolution Queue
                  </h2>
                  <p className="text-[11px] text-[#667085]">
                    {demoMode
                      ? "Read-only preview in Demo Mode — operator mutations disabled"
                      : "Acknowledge or resolve escalated incidents"}
                  </p>
                </div>
                <span className="font-mono text-[11px] text-[#667085] tabular-nums">
                  {escalations.length} total
                </span>
              </div>

              {escalations.length === 0 ? (
                <div className="p-5">
                  <EmptyState
                    title="No escalations in queue"
                    description="Mandatory escalations appear when critical invariants fail."
                  />
                </div>
              ) : (
                <div className="divide-y divide-[#EAECF0]">
                  {escalations.map((esc) => {
                    const isBusy = busyEscalationId === esc.id;
                    return (
                      <div
                        key={esc.id}
                        className="flex flex-col gap-2.5 px-4 py-3 sm:flex-row sm:items-center sm:justify-between"
                      >
                        <div className="min-w-0 space-y-1">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-mono text-[11px] font-semibold text-[#0F172A]">
                              {esc.call_id}
                            </span>
                            <StatusBadge value={esc.severity} />
                            <StatusBadge value={esc.status} />
                          </div>
                          <p className="text-[12px] text-[#475467]">{esc.reason}</p>
                        </div>

                        <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => onInspectCall(esc.call_id)}
                            className="rounded border border-[#E4E7EC] bg-white px-2.5 py-1 text-[11px] font-medium text-[#344054] transition hover:bg-[#F9FAFB]"
                          >
                            Inspect Call
                          </button>

                          {esc.status === "OPEN" && (
                            <button
                              type="button"
                              disabled={demoMode || isBusy}
                              title={demoMode ? "Operator login required" : "Acknowledge escalation"}
                              onClick={() => void handleEscalationAction(esc.id, "ack")}
                              className="inline-flex items-center gap-1 rounded border border-[#FDE68A] bg-[#FFFBEB] px-2.5 py-1 text-[11px] font-medium text-[#92400E] transition hover:bg-[#FEF3C7] disabled:cursor-not-allowed disabled:opacity-45"
                            >
                              <Clock className="h-3 w-3" />
                              Acknowledge
                            </button>
                          )}

                          {esc.status !== "RESOLVED" && (
                            <button
                              type="button"
                              disabled={demoMode || isBusy}
                              title={demoMode ? "Operator login required" : "Resolve escalation"}
                              onClick={() => void handleEscalationAction(esc.id, "resolve")}
                              className="inline-flex items-center gap-1 rounded border border-[#A7F3D0] bg-[#ECFDF5] px-2.5 py-1 text-[11px] font-medium text-[#065F46] transition hover:bg-[#D1FAE5] disabled:cursor-not-allowed disabled:opacity-45"
                            >
                              <CheckCheck className="h-3 w-3" />
                              Resolve
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>
          </div>

          {/* Right Pinned Investigation Dossier (Sentry Issue Detail style) */}
          <aside className="xl:col-span-5">
            <div className="rounded-md border border-[#E4E7EC] bg-white xl:sticky xl:top-16">
              {!selectedViolation ? (
                <div className="p-6">
                  <EmptyState
                    title="Select a finding"
                    description="Click any policy violation on the left to inspect verbatim transcript evidence, timestamps, and confidence calibration."
                  />
                </div>
              ) : (
                <div className="divide-y divide-[#EAECF0]">
                  <div className="flex items-start justify-between gap-3 bg-[#FBFBFC] p-4">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <StatusBadge value={selectedViolation.severity} />
                        <span className="font-mono text-[12px] font-semibold text-[#0F172A]">
                          {selectedViolation.policy_code}
                        </span>
                      </div>
                      <p className="mt-1 font-mono text-[11px] text-[#667085]">
                        {selectedViolation.call_id} · source={selectedViolation.source}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => onInspectCall(selectedViolation.call_id)}
                      className="inline-flex items-center gap-1 rounded-md bg-[#0F172A] px-2.5 py-1.5 text-[11px] font-medium text-white transition hover:bg-[#1E293B]"
                    >
                      Open Call
                      <ArrowUpRight className="h-3.5 w-3.5" />
                    </button>
                  </div>

                  <div className="space-y-2 p-4">
                    <div className="flex items-center justify-between text-[11px]">
                      <span className="font-mono uppercase tracking-[0.06em] text-[#667085]">
                        Transcript Evidence Quote
                      </span>
                      {selectedViolation.timestamp_seconds !== null && (
                        <span className="font-mono font-medium text-[#2563EB] tabular-nums">
                          T+{selectedViolation.timestamp_seconds.toFixed(2)}s
                        </span>
                      )}
                    </div>
                    <blockquote className="rounded border border-[#FECACA] bg-[#FEF2F2]/60 p-3 font-mono text-[12px] leading-relaxed text-[#7F1D1D]">
                      &ldquo;{selectedViolation.evidence_quote}&rdquo;
                    </blockquote>
                  </div>

                  <div className="space-y-3 p-4">
                    <div>
                      <div className="font-mono text-[10px] uppercase tracking-[0.06em] text-[#667085]">
                        Audit Rationale
                      </div>
                      <p className="mt-1 text-[12px] leading-relaxed text-[#0F172A]">
                        {selectedViolation.explanation}
                      </p>
                    </div>

                    <div>
                      <div className="font-mono text-[10px] uppercase tracking-[0.06em] text-[#667085]">
                        Recommended Remediation
                      </div>
                      <p className="mt-1 text-[12px] leading-relaxed text-[#475467]">
                        {selectedViolation.recommended_action}
                      </p>
                    </div>
                  </div>

                  <div className="grid grid-cols-3 divide-x divide-[#EAECF0] bg-[#FBFBFC]">
                    <div className="p-3">
                      <div className="text-[10px] text-[#667085]">Heuristic Conf.</div>
                      <div className="mt-0.5 font-mono text-[13px] font-semibold text-[#0F172A] tabular-nums">
                        {(selectedViolation.heuristic_confidence * 100).toFixed(0)}%
                      </div>
                    </div>
                    <div className="p-3">
                      <div className="text-[10px] text-[#667085]">Calibrated Conf.</div>
                      <div className="mt-0.5 font-mono text-[13px] font-semibold text-[#0F172A] tabular-nums">
                        {selectedViolation.calibrated_confidence !== null
                          ? `${(selectedViolation.calibrated_confidence * 100).toFixed(0)}%`
                          : "uncalibrated"}
                      </div>
                    </div>
                    <div className="p-3">
                      <div className="text-[10px] text-[#667085]">Conf. Source</div>
                      <div className="mt-0.5 font-mono text-[11px] font-medium text-[#344054]">
                        {selectedViolation.confidence_source}
                      </div>
                    </div>
                  </div>

                  {linkedEscalation && (
                    <div className="flex items-center justify-between gap-2 p-4">
                      <div>
                        <div className="text-[11px] text-[#667085]">Linked Escalation</div>
                        <div className="mt-0.5 flex items-center gap-2">
                          <StatusBadge value={linkedEscalation.status} />
                          <span className="text-[11px] text-[#475467]">
                            {linkedEscalation.reason}
                          </span>
                        </div>
                      </div>
                      {linkedEscalation.status !== "RESOLVED" && (
                        <button
                          type="button"
                          disabled={demoMode || busyEscalationId === linkedEscalation.id}
                          onClick={() =>
                            void handleEscalationAction(
                              linkedEscalation.id,
                              linkedEscalation.status === "OPEN" ? "ack" : "resolve"
                            )
                          }
                          className="shrink-0 rounded border border-[#A7F3D0] bg-[#ECFDF5] px-2.5 py-1 text-[11px] font-medium text-[#065F46] transition hover:bg-[#D1FAE5] disabled:cursor-not-allowed disabled:opacity-45"
                        >
                          {linkedEscalation.status === "OPEN" ? "Acknowledge" : "Resolve"}
                        </button>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}

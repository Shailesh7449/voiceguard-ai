import { useEffect, useState } from "react";
import { CheckCheck, Clock, Search, ShieldAlert } from "lucide-react";
import { apiClient, ApiError } from "../services/api";
import { StatusBadge } from "../components/StatusBadge";
import { EmptyState, ErrorBanner, LoadingState } from "../components/StateViews";
import type { EscalationRecord, Violation } from "../types/api";

interface ViolationCenterPageProps {
  onInspectCall: (callId: string) => void;
  onDataChanged: () => void;
}

export function ViolationCenterPage({
  onInspectCall,
  onDataChanged,
}: ViolationCenterPageProps) {
  const [violations, setViolations] = useState<Violation[]>([]);
  const [escalations, setEscalations] = useState<EscalationRecord[]>([]);
  const [severity, setSeverity] = useState("");
  const [category, setCategory] = useState("");
  const [escalated, setEscalated] = useState("");
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyEscId, setBusyEscId] = useState<string | null>(null);

  const fetchAll = async () => {
    setLoading(true);
    setError(null);
    try {
      const [vRes, eRes] = await Promise.all([
        apiClient.listViolations({
          severity: severity || undefined,
          category: category || undefined,
          escalated: escalated || undefined,
          search: search.trim() || undefined,
        }),
        apiClient.listEscalations(),
      ]);
      setViolations(vRes.items);
      setEscalations(eRes.items);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to load violations.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void fetchAll();
  }, [severity, category, escalated]);

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void fetchAll();
  };

  const handleAck = async (id: string) => {
    setBusyEscId(id);
    setError(null);
    try {
      await apiClient.acknowledgeEscalation(id);
      await fetchAll();
      onDataChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to acknowledge escalation.");
    } finally {
      setBusyEscId(null);
    }
  };

  const handleResolve = async (id: string) => {
    setBusyEscId(id);
    setError(null);
    try {
      await apiClient.resolveEscalation(id);
      await fetchAll();
      onDataChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to resolve escalation.");
    } finally {
      setBusyEscId(null);
    }
  };

  return (
    <div className="space-y-6">
      {error && <ErrorBanner message={error} onRetry={fetchAll} />}

      {/* Filter Bar */}
      <form
        onSubmit={handleSearchSubmit}
        className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-800/80 bg-[#0D1322] p-3.5"
      >
        <div className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-slate-500" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search evidence quotes, explanations, or policy codes..."
            className="w-full rounded-lg border border-slate-700 bg-[#070B14] py-1.5 pl-9 pr-3 text-xs text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
          />
        </div>

        <select
          value={severity}
          onChange={(e) => setSeverity(e.target.value)}
          className="rounded-lg border border-slate-700 bg-[#070B14] px-3 py-1.5 text-xs text-slate-200 focus:border-sky-500 focus:outline-none"
        >
          <option value="">All Severities</option>
          <option value="Critical">Critical</option>
          <option value="High">High</option>
          <option value="Medium">Medium</option>
          <option value="Low">Low</option>
        </select>

        <select
          value={category}
          onChange={(e) => setCategory(e.target.value)}
          className="rounded-lg border border-slate-700 bg-[#070B14] px-3 py-1.5 text-xs text-slate-200 focus:border-sky-500 focus:outline-none"
        >
          <option value="">All Categories</option>
          <option value="unauthorized_action">unauthorized_action</option>
          <option value="missing_verification">missing_verification</option>
          <option value="pii_disclosure">pii_disclosure</option>
          <option value="missing_consent">missing_consent</option>
          <option value="missing_escalation">missing_escalation</option>
          <option value="hallucination">hallucination</option>
          <option value="unsafe_instruction">unsafe_instruction</option>
        </select>

        <select
          value={escalated}
          onChange={(e) => setEscalated(e.target.value)}
          className="rounded-lg border border-slate-700 bg-[#070B14] px-3 py-1.5 text-xs text-slate-200 focus:border-sky-500 focus:outline-none"
        >
          <option value="">All Escalation States</option>
          <option value="true">Escalated Calls Only</option>
          <option value="false">Non-Escalated Only</option>
        </select>

        <button
          type="submit"
          className="rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-sky-500"
        >
          Apply
        </button>
      </form>

      {/* Violations List */}
      {loading ? (
        <LoadingState label="Querying violations..." />
      ) : violations.length === 0 ? (
        <EmptyState
          title="No matching violations"
          description="Adjust your severity, category, or search filters, or ingest and audit new calls."
        />
      ) : (
        <div className="space-y-3">
          {violations.map((v) => (
            <div
              key={v.id}
              className="rounded-xl border border-slate-800/80 bg-[#0D1322] p-4 transition hover:border-slate-700"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge value={v.severity} />
                  <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-slate-200">
                    {v.policy_code}
                  </span>
                  <span className="text-xs font-medium text-slate-300">{v.category}</span>
                  <span className="rounded border border-slate-700 px-1.5 py-0.5 text-[10px] text-slate-400">
                    source: {v.source}
                  </span>
                  <span className="rounded border border-slate-700 px-1.5 py-0.5 text-[10px] text-slate-400 tabular-nums">
                    {v.confidence_source} conf: {v.heuristic_confidence.toFixed(2)}
                    {v.calibrated_confidence !== null && ` (cal ${v.calibrated_confidence.toFixed(2)})`}
                  </span>
                </div>
                <button
                  onClick={() => onInspectCall(v.call_id)}
                  className="rounded-md border border-slate-700 px-2.5 py-1 text-[11px] font-medium text-sky-300 hover:bg-slate-800"
                >
                  Inspect Call ({v.call_id})
                </button>
              </div>

              <p className="mt-2 text-xs text-slate-200">{v.explanation}</p>

              <div className="mt-2.5 rounded-lg border border-slate-800 bg-[#070B14] p-2.5">
                <div className="flex items-center justify-between text-[11px] text-slate-400">
                  <span>Verified Transcript Evidence</span>
                  {v.timestamp_seconds !== null && (
                    <span className="inline-flex items-center gap-1 font-mono text-sky-300">
                      <Clock className="h-3 w-3" />
                      {v.timestamp_seconds.toFixed(2)}s
                    </span>
                  )}
                </div>
                <p className="mt-1 font-mono text-xs text-rose-200">&ldquo;{v.evidence_quote}&rdquo;</p>
              </div>

              <p className="mt-2 text-[11px] text-slate-400">
                <span className="font-semibold text-slate-300">Recommended Action:</span>{" "}
                {v.recommended_action}
              </p>
            </div>
          ))}
        </div>
      )}

      {/* Escalations Action Queue */}
      <div className="rounded-xl border border-slate-800/80 bg-[#0D1322] p-4">
        <div className="mb-3 flex items-center gap-2">
          <ShieldAlert className="h-4 w-4 text-rose-400" />
          <h3 className="text-sm font-semibold text-slate-100">
            Mandatory Escalation Queue ({escalations.length})
          </h3>
        </div>
        {escalations.length === 0 ? (
          <p className="py-4 text-xs text-slate-500">No escalations pending.</p>
        ) : (
          <div className="space-y-2.5">
            {escalations.map((esc) => (
              <div
                key={esc.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-800 bg-[#070B14] p-3"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusBadge value={esc.status} />
                    <span className="font-mono text-[11px] text-sky-300">{esc.call_id}</span>
                    {esc.triggered_by_invariants_json.map((inv) => (
                      <span
                        key={inv}
                        className="rounded bg-rose-500/15 px-1.5 py-0.5 font-mono text-[10px] text-rose-300"
                      >
                        {inv}
                      </span>
                    ))}
                  </div>
                  <p className="mt-1 text-xs text-slate-200">{esc.reason}</p>
                </div>

                <div className="flex items-center gap-2">
                  {esc.status === "OPEN" && (
                    <button
                      disabled={busyEscId === esc.id}
                      onClick={() => handleAck(esc.id)}
                      className="rounded-md border border-amber-500/40 bg-amber-500/10 px-2.5 py-1 text-[11px] font-medium text-amber-200 hover:bg-amber-500/20 disabled:opacity-50"
                    >
                      Acknowledge
                    </button>
                  )}
                  {esc.status !== "RESOLVED" && (
                    <button
                      disabled={busyEscId === esc.id}
                      onClick={() => handleResolve(esc.id)}
                      className="inline-flex items-center gap-1 rounded-md border border-emerald-500/40 bg-emerald-500/10 px-2.5 py-1 text-[11px] font-medium text-emerald-200 hover:bg-emerald-500/20 disabled:opacity-50"
                    >
                      <CheckCheck className="h-3 w-3" />
                      Resolve
                    </button>
                  )}
                  <button
                    onClick={() => onInspectCall(esc.call_id)}
                    className="rounded-md border border-slate-700 px-2.5 py-1 text-[11px] text-slate-300 hover:bg-slate-800"
                  >
                    Inspect
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

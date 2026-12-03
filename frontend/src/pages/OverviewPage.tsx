import {
  Activity,
  AlertOctagon,
  ArrowUpRight,
  CheckCircle2,
  Flame,
  ShieldAlert,
} from "lucide-react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { StatusBadge } from "../components/StatusBadge";
import { EmptyState, ErrorBanner, LoadingState } from "../components/StateViews";
import type { AuditRunDetail, EscalationRecord, OverviewMetrics } from "../types/api";

interface OverviewPageProps {
  metrics: OverviewMetrics | null;
  recentAudits: AuditRunDetail[];
  escalations: EscalationRecord[];
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  onInspectCall: (callId: string) => void;
  onOpenIngest: () => void;
  onNavigateViolations: () => void;
}

const RISK_COLORS: Record<string, string> = {
  Critical: "#f43f5e",
  High: "#f59e0b",
  Medium: "#38bdf8",
  Low: "#10b981",
};

export function OverviewPage({
  metrics,
  recentAudits,
  escalations,
  loading,
  error,
  onRetry,
  onInspectCall,
  onOpenIngest,
  onNavigateViolations,
}: OverviewPageProps) {
  if (loading && !metrics) {
    return <LoadingState label="Loading compliance overview..." />;
  }
  if (error && !metrics) {
    return <ErrorBanner message={error} onRetry={onRetry} />;
  }
  if (!metrics) {
    return null;
  }

  const riskPieData = Object.entries(metrics.risk_distribution).map(([name, value]) => ({
    name,
    value,
    color: RISK_COLORS[name] ?? "#64748b",
  }));
  const hasRiskData = riskPieData.some((d) => d.value > 0);

  const kpis = [
    {
      label: "Total Calls",
      value: metrics.total_calls.toLocaleString(),
      sub: `${metrics.audited_calls} audited · ${metrics.requires_review_calls} review`,
      icon: Activity,
      accent: "text-sky-400",
    },
    {
      label: "Compliance Rate",
      value: `${metrics.compliance_rate.toFixed(1)}%`,
      sub: `${metrics.completed_audits} completed audits`,
      icon: CheckCircle2,
      accent: "text-emerald-400",
    },
    {
      label: "Critical Violations",
      value: metrics.critical_violations.toLocaleString(),
      sub: `${metrics.total_violations} total violations`,
      icon: AlertOctagon,
      accent: "text-rose-400",
    },
    {
      label: "Open Escalations",
      value: metrics.open_escalations.toLocaleString(),
      sub: `Avg risk ${metrics.avg_risk_score.toFixed(1)}/100`,
      icon: Flame,
      accent: "text-amber-400",
    },
  ];

  return (
    <div className="space-y-6">
      {error && <ErrorBanner message={error} onRetry={onRetry} />}

      {/* KPI Strip */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {kpis.map((kpi) => {
          const Icon = kpi.icon;
          return (
            <div
              key={kpi.label}
              className="rounded-xl border border-slate-800/80 bg-[#0D1322] p-4 transition hover:border-slate-700"
            >
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-slate-400">{kpi.label}</span>
                <Icon className={`h-4 w-4 ${kpi.accent}`} />
              </div>
              <div className="mt-2 text-2xl font-semibold tracking-tight text-slate-100 tabular-nums">
                {kpi.value}
              </div>
              <p className="mt-1 text-xs text-slate-400">{kpi.sub}</p>
            </div>
          );
        })}
      </div>

      {metrics.total_calls === 0 ? (
        <EmptyState
          title="No calls ingested yet"
          description="Ingest a WAV/MP3 call recording or conversation transcript to run real Faster-Whisper transcription, deterministic safety invariants, and risk scoring."
          actionLabel="Ingest First Call"
          onAction={onOpenIngest}
        />
      ) : (
        <>
          {/* Charts Row */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            {/* Call Volume */}
            <div className="rounded-xl border border-slate-800/80 bg-[#0D1322] p-4 lg:col-span-2">
              <div className="mb-3 flex items-center justify-between">
                <div>
                  <h3 className="text-sm font-semibold text-slate-100">Call Volume &amp; Audit Throughput</h3>
                  <p className="text-xs text-slate-400">Ingested vs. audited calls grouped by UTC hour</p>
                </div>
              </div>
              {metrics.call_volume_series.length === 0 ? (
                <div className="flex h-56 items-center justify-center text-xs text-slate-500">
                  No call volume buckets recorded.
                </div>
              ) : (
                <div className="h-56 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={metrics.call_volume_series}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                      <XAxis dataKey="bucket" tick={{ fill: "#94a3b8", fontSize: 11 }} />
                      <YAxis allowDecimals={false} tick={{ fill: "#94a3b8", fontSize: 11 }} />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: "#0b1120",
                          borderColor: "#334155",
                          borderRadius: "8px",
                          fontSize: "12px",
                        }}
                      />
                      <Area
                        type="monotone"
                        dataKey="calls"
                        name="Ingested"
                        stroke="#38bdf8"
                        fill="#38bdf8"
                        fillOpacity={0.2}
                      />
                      <Area
                        type="monotone"
                        dataKey="audited"
                        name="Audited"
                        stroke="#10b981"
                        fill="#10b981"
                        fillOpacity={0.18}
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>

            {/* Risk Distribution */}
            <div className="rounded-xl border border-slate-800/80 bg-[#0D1322] p-4">
              <h3 className="text-sm font-semibold text-slate-100">Risk Distribution</h3>
              <p className="text-xs text-slate-400">Completed audits by risk tier</p>
              {!hasRiskData ? (
                <div className="flex h-56 items-center justify-center text-xs text-slate-500">
                  No completed audits yet.
                </div>
              ) : (
                <div className="mt-2 flex h-56 flex-col items-center justify-center">
                  <ResponsiveContainer width="100%" height={175}>
                    <PieChart>
                      <Pie
                        data={riskPieData.filter((d) => d.value > 0)}
                        dataKey="value"
                        nameKey="name"
                        innerRadius={45}
                        outerRadius={70}
                        paddingAngle={3}
                      >
                        {riskPieData
                          .filter((d) => d.value > 0)
                          .map((entry) => (
                            <Cell key={entry.name} fill={entry.color} />
                          ))}
                      </Pie>
                      <Tooltip
                        contentStyle={{
                          backgroundColor: "#0b1120",
                          borderColor: "#334155",
                          borderRadius: "8px",
                          fontSize: "12px",
                        }}
                      />
                    </PieChart>
                  </ResponsiveContainer>
                  <div className="flex flex-wrap justify-center gap-3 text-[11px] text-slate-300">
                    {riskPieData.map((d) => (
                      <span key={d.name} className="inline-flex items-center gap-1.5">
                        <span
                          className="h-2 w-2 rounded-full"
                          style={{ backgroundColor: d.color }}
                        />
                        {d.name}: {d.value}
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>

          {/* Violation Trends & Escalation Summary */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="rounded-xl border border-slate-800/80 bg-[#0D1322] p-4">
              <div className="mb-3 flex items-center justify-between">
                <div>
                  <h3 className="text-sm font-semibold text-slate-100">Violation Trends by Category</h3>
                  <p className="text-xs text-slate-400">Severity breakdown across detected findings</p>
                </div>
                <button
                  onClick={onNavigateViolations}
                  className="inline-flex items-center gap-1 text-xs font-medium text-sky-400 hover:text-sky-300"
                >
                  Violation Center
                  <ArrowUpRight className="h-3.5 w-3.5" />
                </button>
              </div>
              {metrics.violation_trends.length === 0 ? (
                <div className="flex h-52 items-center justify-center text-xs text-slate-500">
                  Zero violations recorded across audited calls.
                </div>
              ) : (
                <div className="h-52 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={metrics.violation_trends}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                      <XAxis dataKey="category" tick={{ fill: "#94a3b8", fontSize: 10 }} />
                      <YAxis allowDecimals={false} tick={{ fill: "#94a3b8", fontSize: 11 }} />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: "#0b1120",
                          borderColor: "#334155",
                          borderRadius: "8px",
                          fontSize: "12px",
                        }}
                      />
                      <Bar dataKey="critical" stackId="a" fill="#f43f5e" name="Critical" />
                      <Bar dataKey="high" stackId="a" fill="#f59e0b" name="High" />
                      <Bar dataKey="medium" stackId="a" fill="#38bdf8" name="Medium" />
                      <Bar dataKey="low" stackId="a" fill="#64748b" name="Low" />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>

            <div className="rounded-xl border border-slate-800/80 bg-[#0D1322] p-4">
              <div className="mb-3 flex items-center justify-between">
                <div>
                  <h3 className="text-sm font-semibold text-slate-100">Escalation Summary</h3>
                  <p className="text-xs text-slate-400">Mandatory escalations triggered by critical invariants</p>
                </div>
                <ShieldAlert className="h-4 w-4 text-rose-400" />
              </div>
              {escalations.length === 0 ? (
                <div className="flex h-52 items-center justify-center text-xs text-slate-500">
                  No escalations recorded.
                </div>
              ) : (
                <div className="max-h-52 space-y-2.5 overflow-y-auto pr-1">
                  {escalations.slice(0, 6).map((esc) => (
                    <div
                      key={esc.id}
                      className="flex items-start justify-between gap-3 rounded-lg border border-slate-800 bg-[#070B14] p-3"
                    >
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <StatusBadge value={esc.status} />
                          <span className="font-mono text-[11px] text-slate-400">{esc.call_id}</span>
                        </div>
                        <p className="mt-1.5 line-clamp-2 text-xs text-slate-200">{esc.reason}</p>
                      </div>
                      <button
                        onClick={() => onInspectCall(esc.call_id)}
                        className="shrink-0 rounded-md border border-slate-700 px-2.5 py-1 text-[11px] font-medium text-slate-200 hover:bg-slate-800"
                      >
                        Inspect
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* Recent Audit Activity */}
          <div className="rounded-xl border border-slate-800/80 bg-[#0D1322] p-4">
            <h3 className="mb-3 text-sm font-semibold text-slate-100">Recent Audit Activity</h3>
            {recentAudits.length === 0 ? (
              <p className="py-6 text-center text-xs text-slate-500">
                No audit runs executed yet.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-800 text-slate-400">
                      <th className="pb-2.5 font-medium">Audit ID</th>
                      <th className="pb-2.5 font-medium">Call ID</th>
                      <th className="pb-2.5 font-medium">Outcome</th>
                      <th className="pb-2.5 font-medium">Risk Score</th>
                      <th className="pb-2.5 font-medium">Violations</th>
                      <th className="pb-2.5 font-medium">Policy / Model</th>
                      <th className="pb-2.5 text-right font-medium">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {recentAudits.map((run) => (
                      <tr key={run.id} className="hover:bg-slate-800/30">
                        <td className="py-2.5 font-mono text-slate-300">{run.id}</td>
                        <td className="py-2.5 font-mono text-sky-300">{run.call_id}</td>
                        <td className="py-2.5">
                          <StatusBadge value={run.compliance_outcome ?? run.status} />
                        </td>
                        <td className="py-2.5 tabular-nums text-slate-200">
                          {run.risk_score !== null ? `${run.risk_score.toFixed(1)} (${run.risk_level})` : "—"}
                        </td>
                        <td className="py-2.5 tabular-nums text-slate-300">{run.violations.length}</td>
                        <td className="py-2.5 text-slate-400">
                          v{run.policy_version} · {run.model_version}
                        </td>
                        <td className="py-2.5 text-right">
                          <button
                            onClick={() => onInspectCall(run.call_id)}
                            className="rounded-md border border-slate-700 px-2.5 py-1 text-[11px] font-medium text-slate-200 hover:bg-slate-800"
                          >
                            Inspect
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}

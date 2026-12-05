import { ArrowUpRight } from "lucide-react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { EmptyState, ErrorBanner, LoadingState } from "../components/StateViews";
import { StatusBadge } from "../components/StatusBadge";
import type { AuditRunDetail, EscalationRecord, OverviewMetrics } from "../types/api";

interface OverviewPageProps {
  metrics: OverviewMetrics | null;
  recentAudits: AuditRunDetail[];
  escalations: EscalationRecord[];
  loading: boolean;
  error: string | null;
  demoMode: boolean;
  onRetry: () => void;
  onInspectCall: (callId: string) => void;
  onOpenIngest: () => void;
  onNavigateViolations: () => void;
}

const TOOLTIP_STYLE = {
  backgroundColor: "#FFFFFF",
  borderColor: "#E4E7EC",
  borderRadius: "6px",
  fontSize: "12px",
  color: "#0F172A",
  boxShadow: "0 4px 12px rgba(15, 23, 42, 0.08)",
};

export function OverviewPage({
  metrics,
  recentAudits,
  escalations,
  loading,
  error,
  demoMode,
  onRetry,
  onInspectCall,
  onOpenIngest,
  onNavigateViolations,
}: OverviewPageProps) {
  if (loading && !metrics) {
    return <LoadingState label="Loading compliance summary..." />;
  }
  if (error && !metrics) {
    return <ErrorBanner message={error} onRetry={onRetry} />;
  }
  if (!metrics) {
    return null;
  }

  const riskTiers = [
    { name: "Critical", value: metrics.risk_distribution["Critical"] ?? 0, bar: "bg-[#DC2626]" },
    { name: "High", value: metrics.risk_distribution["High"] ?? 0, bar: "bg-[#D97706]" },
    { name: "Medium", value: metrics.risk_distribution["Medium"] ?? 0, bar: "bg-[#2563EB]" },
    { name: "Low", value: metrics.risk_distribution["Low"] ?? 0, bar: "bg-[#059669]" },
  ];
  const totalRisk = riskTiers.reduce((acc, item) => acc + item.value, 0);
  const openEscalations = escalations.filter((esc) => esc.status !== "RESOLVED");

  return (
    <div className="space-y-5">
      {/* Executive Page Header */}
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[#E4E7EC] pb-4">
        <div>
          <div className="font-mono text-[10px] font-medium uppercase tracking-[0.08em] text-[#667085]">
            {demoMode ? "Sandbox Summary Ledger" : "Production Compliance Ledger"}
          </div>
          <h1 className="mt-1 text-[20px] font-semibold tracking-tight text-[#0F172A]">
            Executive Compliance Overview
          </h1>
        </div>

        <div className="flex items-center gap-3 text-[12px]">
          <span className="font-mono text-[11px] text-[#475467] tabular-nums">
            Audit p50 {metrics.p50_audit_latency_ms.toFixed(0)}ms · p95{" "}
            {metrics.p95_audit_latency_ms.toFixed(0)}ms
          </span>
          <button
            type="button"
            onClick={onNavigateViolations}
            className="shrink-0 whitespace-nowrap rounded-md border border-[#D0D5DD] bg-white px-3 py-1.5 text-[12px] font-medium text-[#0F172A] transition hover:bg-[#F9FAFB]"
          >
            Open Triage Queue →
          </button>
        </div>
      </div>

      {/* Unified Horizontal Ledger KPI Strip (Monochrome ink figures, micro-delta subtext) */}
      <section className="grid grid-cols-1 divide-y divide-[#EAECF0] overflow-hidden rounded-md border border-[#E4E7EC] bg-white sm:grid-cols-2 sm:divide-x sm:divide-y-0 lg:grid-cols-4">
        <div className="p-4">
          <div className="flex items-center justify-between text-[11px] font-medium text-[#475467]">
            <span>Compliance Rate</span>
            <span className="font-mono text-[10px] text-[#059669]">PASS RATIO</span>
          </div>
          <div className="mt-2 font-mono text-[26px] font-semibold leading-none tracking-tight text-[#0F172A] tabular-nums">
            {metrics.compliance_rate.toFixed(1)}%
          </div>
          <div className="mt-2 text-[11px] text-[#667085] tabular-nums">
            {metrics.completed_audits} completed · {metrics.failed_audits} failed runs
          </div>
        </div>

        <div className="p-4">
          <div className="flex items-center justify-between text-[11px] font-medium text-[#475467]">
            <span>Audited Calls</span>
            <span className="font-mono text-[10px] text-[#667085]">TOTAL VOLUME</span>
          </div>
          <div className="mt-2 font-mono text-[26px] font-semibold leading-none tracking-tight text-[#0F172A] tabular-nums">
            {metrics.total_calls.toLocaleString()}
          </div>
          <div className="mt-2 text-[11px] text-[#667085] tabular-nums">
            {metrics.audited_calls} audited · {metrics.requires_review_calls} awaiting review
          </div>
        </div>

        <div className="p-4">
          <div className="flex items-center justify-between text-[11px] font-medium text-[#475467]">
            <span>Critical Findings</span>
            <span className="font-mono text-[10px] text-[#DC2626]">BREACHES</span>
          </div>
          <div className="mt-2 font-mono text-[26px] font-semibold leading-none tracking-tight text-[#0F172A] tabular-nums">
            {metrics.critical_violations.toLocaleString()}
          </div>
          <div className="mt-2 text-[11px] text-[#667085] tabular-nums">
            {metrics.total_violations} verified findings across all tiers
          </div>
        </div>

        <div className="p-4">
          <div className="flex items-center justify-between text-[11px] font-medium text-[#475467]">
            <span>Fraud-Risk / Escalations</span>
            <span className="font-mono text-[10px] text-[#D97706]">FRAUD &amp; QUEUE</span>
          </div>
          <div className="mt-2 font-mono text-[26px] font-semibold leading-none tracking-tight text-[#0F172A] tabular-nums">
            {(metrics.fraud_risk_calls ?? 0).toLocaleString()} /{" "}
            {metrics.open_escalations.toLocaleString()}
          </div>
          <div className="mt-2 text-[11px] text-[#667085] tabular-nums">
            Mean risk {metrics.avg_risk_score.toFixed(1)}/100 ·{" "}
            {metrics.transcription_summary?.completed ?? 0} STT ok
          </div>
        </div>
      </section>

      {/* Asymmetric Analytics Sheet */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Call & Audit Volume */}
        <div className="rounded-md border border-[#E4E7EC] bg-white p-4 lg:col-span-5">
          <div className="mb-3 flex items-center justify-between">
            <div>
              <h2 className="text-[13px] font-semibold text-[#0F172A]">
                Ingestion & Audit Throughput
              </h2>
              <p className="text-[11px] text-[#667085]">
                Time-bucketed call arrivals vs completed audits
              </p>
            </div>
            <div className="flex items-center gap-3 font-mono text-[10px] text-[#475467]">
              <span className="inline-flex items-center gap-1">
                <span className="h-2 w-2 rounded-xs bg-[#0F172A]" />
                Calls
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="h-2 w-2 rounded-xs bg-[#2563EB]" />
                Audited
              </span>
            </div>
          </div>
          <div className="h-52">
            {metrics.call_volume_series.length === 0 ? (
              <EmptyState
                title="No throughput telemetry"
                description="Ingest WAV/MP3 audio or transcripts to chart pipeline volume."
              />
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart
                  data={metrics.call_volume_series}
                  margin={{ top: 8, right: 8, left: -24, bottom: 0 }}
                >
                  <CartesianGrid stroke="#EAECF0" vertical={false} />
                  <XAxis
                    dataKey="bucket"
                    tick={{ fill: "#667085", fontSize: 10 }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <YAxis
                    allowDecimals={false}
                    tick={{ fill: "#667085", fontSize: 10 }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <Tooltip contentStyle={TOOLTIP_STYLE} />
                  <Area
                    type="monotone"
                    dataKey="calls"
                    name="Calls"
                    stroke="#0F172A"
                    strokeWidth={1.75}
                    fill="#0F172A"
                    fillOpacity={0.06}
                    isAnimationActive={false}
                  />
                  <Area
                    type="monotone"
                    dataKey="audited"
                    name="Audited"
                    stroke="#2563EB"
                    strokeWidth={1.75}
                    fill="#2563EB"
                    fillOpacity={0.08}
                    isAnimationActive={false}
                  />
                </AreaChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>

        {/* Category Severity Breakdown */}
        <div className="rounded-md border border-[#E4E7EC] bg-white p-4 lg:col-span-4">
          <div className="mb-3 flex items-center justify-between">
            <div>
              <h2 className="text-[13px] font-semibold text-[#0F172A]">
                Findings by Policy Category
              </h2>
              <p className="text-[11px] text-[#667085]">
                Verified policy incidents grouped by type
              </p>
            </div>
            <button
              type="button"
              onClick={onNavigateViolations}
              className="text-[11px] font-medium text-[#2563EB] hover:underline"
            >
              Inspect →
            </button>
          </div>
          <div className="h-52">
            {metrics.violation_trends.length === 0 ? (
              <EmptyState
                title="Zero category findings"
                description="All audited calls satisfy active compliance policies."
              />
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={metrics.violation_trends}
                  margin={{ top: 8, right: 6, left: -24, bottom: 0 }}
                >
                  <CartesianGrid stroke="#EAECF0" vertical={false} />
                  <XAxis
                    dataKey="category"
                    tick={{ fill: "#667085", fontSize: 10 }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <YAxis
                    allowDecimals={false}
                    tick={{ fill: "#667085", fontSize: 10 }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <Tooltip contentStyle={TOOLTIP_STYLE} />
                  <Bar dataKey="critical" stackId="a" fill="#DC2626" name="Critical" isAnimationActive={false} />
                  <Bar dataKey="high" stackId="a" fill="#D97706" name="High" isAnimationActive={false} />
                  <Bar dataKey="medium" stackId="a" fill="#2563EB" name="Medium" isAnimationActive={false} />
                  <Bar
                    dataKey="low"
                    stackId="a"
                    fill="#94A3B8"
                    name="Low"
                    radius={[2, 2, 0, 0]}
                    isAnimationActive={false}
                  />
                </BarChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>

        {/* Horizontal Segmented Risk Allocation Ledger */}
        <div className="flex flex-col justify-between rounded-md border border-[#E4E7EC] bg-white p-4 lg:col-span-3">
          <div>
            <h2 className="text-[13px] font-semibold text-[#0F172A]">
              Portfolio Risk Tiers
            </h2>
            <p className="text-[11px] text-[#667085]">
              Distribution across completed audits
            </p>
          </div>

          {totalRisk === 0 ? (
            <div className="my-auto py-8 text-center text-xs text-[#667085]">
              No completed audits yet
            </div>
          ) : (
            <>
              <div className="my-4 flex h-3 w-full overflow-hidden rounded-sm bg-[#F1F3F6]">
                {riskTiers.map((tier) => {
                  const pct = (tier.value / totalRisk) * 100;
                  if (pct <= 0) return null;
                  return (
                    <div
                      key={tier.name}
                      style={{ width: `${pct}%` }}
                      className={`${tier.bar} border-r border-white last:border-r-0`}
                      title={`${tier.name}: ${tier.value}`}
                    />
                  );
                })}
              </div>

              <div className="divide-y divide-[#EAECF0] border-t border-[#EAECF0]">
                {riskTiers.map((tier) => {
                  const pct = totalRisk > 0 ? ((tier.value / totalRisk) * 100).toFixed(0) : "0";
                  return (
                    <div
                      key={tier.name}
                      className="flex items-center justify-between py-2 text-[12px]"
                    >
                      <span className="inline-flex items-center gap-2 text-[#344054]">
                        <span className={`h-2 w-2 rounded-xs ${tier.bar}`} />
                        {tier.name}
                      </span>
                      <span className="font-mono text-[#0F172A] tabular-nums">
                        {tier.value}{" "}
                        <span className="text-[#98A2B3]">({pct}%)</span>
                      </span>
                    </div>
                  );
                })}
              </div>
            </>
          )}
        </div>
      </section>

      {/* Decision Ledger & Escalations */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <div className="overflow-hidden rounded-md border border-[#E4E7EC] bg-white lg:col-span-7">
          <div className="flex items-center justify-between border-b border-[#EAECF0] bg-[#FBFBFC] px-4 py-2.5">
            <h2 className="text-[13px] font-semibold text-[#0F172A]">
              Recent Audit Decisions
            </h2>
            <span className="font-mono text-[11px] text-[#667085] tabular-nums">
              {recentAudits.length} records
            </span>
          </div>

          {recentAudits.length === 0 ? (
            <div className="p-5">
              <EmptyState
                title="No audits recorded"
                description="Ingest an audio recording or transcript to begin compliance auditing."
                actionLabel={!demoMode ? "Ingest Call" : undefined}
                onAction={!demoMode ? onOpenIngest : undefined}
              />
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-[12px]">
                <thead>
                  <tr className="border-b border-[#EAECF0] text-[11px] font-medium text-[#667085]">
                    <th className="px-4 py-2 font-medium">Call Reference</th>
                    <th className="px-3 py-2 font-medium">Auditor Model</th>
                    <th className="px-3 py-2 font-medium">Risk</th>
                    <th className="px-3 py-2 font-medium">Outcome</th>
                    <th className="px-4 py-2 text-right font-medium">Dossier</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#EAECF0]">
                  {recentAudits.slice(0, 7).map((audit) => (
                    <tr
                      key={audit.id}
                      onClick={() => onInspectCall(audit.call_id)}
                      className="cursor-pointer transition hover:bg-[#F9FAFB]"
                    >
                      <td className="px-4 py-2 font-mono text-[11px] font-medium text-[#0F172A]">
                        {audit.call_id}
                      </td>
                      <td className="px-3 py-2 font-mono text-[11px] text-[#475467]">
                        {audit.model_version}
                      </td>
                      <td className="px-3 py-2">
                        <div className="flex items-center gap-2">
                          <span className="font-mono font-medium text-[#0F172A] tabular-nums">
                            {audit.risk_score !== null ? audit.risk_score.toFixed(0) : "--"}
                          </span>
                          <StatusBadge value={audit.risk_level ?? audit.status} />
                        </div>
                      </td>
                      <td className="px-3 py-2">
                        <StatusBadge value={audit.compliance_outcome ?? audit.status} />
                      </td>
                      <td className="px-4 py-2 text-right">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onInspectCall(audit.call_id);
                          }}
                          className="inline-flex items-center gap-1 rounded border border-[#E4E7EC] bg-white px-2 py-0.5 text-[11px] font-medium text-[#344054] transition hover:border-[#D0D5DD] hover:text-[#0F172A]"
                        >
                          Inspect
                          <ArrowUpRight className="h-3 w-3" />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="overflow-hidden rounded-md border border-[#E4E7EC] bg-white lg:col-span-5">
          <div className="flex items-center justify-between border-b border-[#EAECF0] bg-[#FBFBFC] px-4 py-2.5">
            <h2 className="text-[13px] font-semibold text-[#0F172A]">
              Open Escalation Queue
            </h2>
            <button
              type="button"
              onClick={onNavigateViolations}
              className="text-[11px] font-medium text-[#2563EB] hover:underline"
            >
              Manage all →
            </button>
          </div>
          {openEscalations.length === 0 ? (
            <div className="p-5">
              <EmptyState
                title="Escalation queue clear"
                description="All critical incidents have been acknowledged or resolved."
              />
            </div>
          ) : (
            <div className="divide-y divide-[#EAECF0]">
              {openEscalations.slice(0, 5).map((esc) => (
                <div
                  key={esc.id}
                  className="flex items-start justify-between gap-3 px-4 py-2.5 transition hover:bg-[#F9FAFB]"
                >
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-mono text-[11px] font-medium text-[#0F172A]">
                        {esc.call_id}
                      </span>
                      <StatusBadge value={esc.severity} />
                      <StatusBadge value={esc.status} />
                    </div>
                    <p className="line-clamp-2 text-[12px] text-[#475467]">
                      {esc.reason}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => onInspectCall(esc.call_id)}
                    className="shrink-0 rounded border border-[#E4E7EC] bg-white px-2 py-0.5 text-[11px] font-medium text-[#344054] transition hover:border-[#D0D5DD] hover:text-[#0F172A]"
                  >
                    Open
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      </section>
    </div>
  );
}

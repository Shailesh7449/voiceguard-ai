import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  BookOpenCheck,
  HeartPulse,
  KeyRound,
  LayoutDashboard,
  Menu,
  Search,
  ShieldAlert,
  ShieldCheck,
  Upload,
  X,
} from "lucide-react";
import {
  apiClient,
  ApiError,
  getOperatorApiKey,
  setOperatorApiKey,
} from "./services/api";
import { AuthGateModal } from "./components/AuthGateModal";
import { IngestModal } from "./components/IngestModal";
import { StatusBadge } from "./components/StatusBadge";
import { OverviewPage } from "./pages/OverviewPage";
import { LiveMonitoringPage } from "./pages/LiveMonitoringPage";
import { ViolationCenterPage } from "./pages/ViolationCenterPage";
import { CallInspectorPage } from "./pages/CallInspectorPage";
import { PolicyManagerPage } from "./pages/PolicyManagerPage";
import { SystemHealthPage } from "./pages/SystemHealthPage";
import type {
  AuditRunDetail,
  CallSummary,
  EscalationRecord,
  HealthResponse,
  OverviewMetrics,
  PageId,
} from "./types/api";

const NAV_ITEMS: Array<{ id: PageId; label: string; icon: typeof LayoutDashboard }> = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "monitoring", label: "Live Monitoring", icon: Activity },
  { id: "violations", label: "Violation Center", icon: ShieldAlert },
  { id: "inspector", label: "Call Inspector", icon: Search },
  { id: "policies", label: "Policy Manager", icon: BookOpenCheck },
  { id: "health", label: "System Health", icon: HeartPulse },
];

export function App() {
  const [page, setPage] = useState<PageId>("overview");
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [ingestOpen, setIngestOpen] = useState(false);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [metrics, setMetrics] = useState<OverviewMetrics | null>(null);
  const [calls, setCalls] = useState<CallSummary[]>([]);
  const [recentAudits, setRecentAudits] = useState<AuditRunDetail[]>([]);
  const [escalations, setEscalations] = useState<EscalationRecord[]>([]);
  const [selectedCallId, setSelectedCallId] = useState<string | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [autoRefresh, setAutoRefresh] = useState(true);

  const refreshCoreData = useCallback(async () => {
    setError(null);
    try {
      const h = await apiClient.getHealth();
      setHealth(h);
    } catch {
      // Surface backend connectivity failure via protected requests or below
    }

    try {
      const [m, cRes, aRes, eRes] = await Promise.all([
        apiClient.getOverviewMetrics(),
        apiClient.listCalls({ limit: 100 }),
        apiClient.listAudits(12),
        apiClient.listEscalations(),
      ]);
      setMetrics(m);
      setCalls(cRes.items);
      setRecentAudits(aRes.items);
      setEscalations(eRes.items);
      setAuthModalOpen(false);
      setAuthError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setAuthError(getOperatorApiKey() ? "Invalid or expired API key." : null);
        setAuthModalOpen(true);
      } else {
        setError(
          err instanceof ApiError
            ? err.detail
            : "Unable to reach VoiceGuard API. Verify backend server is running."
        );
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshCoreData();
  }, [refreshCoreData]);

  useEffect(() => {
    if (!autoRefresh || authModalOpen) return;
    const timer = window.setInterval(() => {
      void refreshCoreData();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [autoRefresh, authModalOpen, refreshCoreData]);

  const handleInspectCall = (callId: string) => {
    setSelectedCallId(callId);
    setPage("inspector");
    setMobileNavOpen(false);
  };

  const handleSubmitKey = (key: string) => {
    setOperatorApiKey(key);
    setAuthError(null);
    setLoading(true);
    void refreshCoreData();
  };

  const handleClearKey = () => {
    setOperatorApiKey("");
    setMetrics(null);
    setCalls([]);
    setRecentAudits([]);
    setEscalations([]);
    setAuthModalOpen(true);
  };

  return (
    <div className="flex min-h-screen bg-[#070B14] text-slate-100">
      {/* Sidebar */}
      <aside
        className={`fixed inset-y-0 left-0 z-40 flex w-64 flex-col border-r border-slate-800/80 bg-[#0A0F1D] transition-transform lg:static lg:translate-x-0 ${
          mobileNavOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="flex items-center justify-between border-b border-slate-800/80 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-sky-500/15 text-sky-400">
              <ShieldCheck className="h-5 w-5" />
            </div>
            <div>
              <div className="text-sm font-semibold tracking-tight text-slate-100">VoiceGuard AI</div>
              <div className="text-[10px] font-medium uppercase tracking-wider text-slate-500">
                Safety &amp; Invariants
              </div>
            </div>
          </div>
          <button
            onClick={() => setMobileNavOpen(false)}
            className="rounded-lg p-1 text-slate-400 lg:hidden"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <nav className="flex-1 space-y-1 p-3">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = page === item.id;
            return (
              <button
                key={item.id}
                onClick={() => {
                  setPage(item.id);
                  setMobileNavOpen(false);
                }}
                className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-xs font-medium transition ${
                  active
                    ? "bg-sky-500/15 text-sky-300 border border-sky-500/25"
                    : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-200 border border-transparent"
                }`}
              >
                <Icon className="h-4 w-4" />
                {item.label}
              </button>
            );
          })}
        </nav>

        <div className="space-y-2.5 border-t border-slate-800/80 p-4 text-xs">
          <div className="flex items-center justify-between">
            <span className="text-slate-500">API Status</span>
            {health ? <StatusBadge value={health.status} /> : <StatusBadge value="UNKNOWN" />}
          </div>
          <button
            onClick={() => setAuthModalOpen(true)}
            className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-slate-800 bg-[#070B14] py-1.5 text-[11px] text-slate-300 hover:bg-slate-800"
          >
            <KeyRound className="h-3.5 w-3.5 text-sky-400" />
            {getOperatorApiKey() ? "Switch API Key" : "Set API Key"}
          </button>
          {getOperatorApiKey() && (
            <button
              onClick={handleClearKey}
              className="w-full text-center text-[11px] text-slate-500 hover:text-slate-300"
            >
              Lock Session
            </button>
          )}
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex items-center justify-between border-b border-slate-800/80 bg-[#070B14]/90 px-4 py-3 backdrop-blur-md sm:px-6">
          <div className="flex items-center gap-3">
            <button
              onClick={() => setMobileNavOpen(true)}
              className="rounded-lg border border-slate-800 p-1.5 text-slate-300 lg:hidden"
              aria-label="Open menu"
            >
              <Menu className="h-4 w-4" />
            </button>
            <div>
              <h1 className="text-base font-semibold text-slate-100">
                {NAV_ITEMS.find((n) => n.id === page)?.label}
              </h1>
              <p className="hidden text-[11px] text-slate-400 sm:block">
                Real-time deterministic invariant verification &amp; semantic voice call auditing
              </p>
            </div>
          </div>

          <button
            onClick={() => setIngestOpen(true)}
            className="inline-flex items-center gap-2 rounded-lg bg-sky-600 px-3.5 py-2 text-xs font-medium text-white shadow-xs transition hover:bg-sky-500"
          >
            <Upload className="h-3.5 w-3.5" />
            Ingest Call
          </button>
        </header>

        <main className="mx-auto w-full max-w-7xl flex-1 p-4 sm:p-6">
          {page === "overview" && (
            <OverviewPage
              metrics={metrics}
              recentAudits={recentAudits}
              escalations={escalations}
              loading={loading}
              error={error}
              onRetry={() => void refreshCoreData()}
              onInspectCall={handleInspectCall}
              onOpenIngest={() => setIngestOpen(true)}
              onNavigateViolations={() => setPage("violations")}
            />
          )}

          {page === "monitoring" && (
            <LiveMonitoringPage
              calls={calls}
              metrics={metrics}
              loading={loading}
              error={error}
              autoRefresh={autoRefresh}
              onToggleAutoRefresh={() => setAutoRefresh((v) => !v)}
              onRefresh={() => void refreshCoreData()}
              onInspectCall={handleInspectCall}
              onOpenIngest={() => setIngestOpen(true)}
            />
          )}

          {page === "violations" && (
            <ViolationCenterPage
              onInspectCall={handleInspectCall}
              onDataChanged={() => void refreshCoreData()}
            />
          )}

          {page === "inspector" && (
            <CallInspectorPage
              selectedCallId={selectedCallId}
              calls={calls}
              onSelectCall={setSelectedCallId}
              onDataChanged={() => void refreshCoreData()}
            />
          )}

          {page === "policies" && <PolicyManagerPage />}

          {page === "health" && (
            <SystemHealthPage
              health={health}
              metrics={metrics}
              loading={loading}
              error={error}
              onRefresh={() => void refreshCoreData()}
            />
          )}
        </main>
      </div>

      <IngestModal
        open={ingestOpen}
        onClose={() => setIngestOpen(false)}
        onIngested={(callId) => {
          void refreshCoreData();
          handleInspectCall(callId);
        }}
      />

      <AuthGateModal
        open={authModalOpen}
        errorMessage={authError}
        onSubmitKey={handleSubmitKey}
        onClose={getOperatorApiKey() ? () => setAuthModalOpen(false) : undefined}
      />
    </div>
  );
}

export default App;

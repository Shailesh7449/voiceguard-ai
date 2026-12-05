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
  isDemoMode,
  setDemoMode,
  setOperatorApiKey,
} from "./services/api";
import { cn } from "./lib/cn";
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
  ProcessingJob,
} from "./types/api";

const NAV_ITEMS: Array<{
  id: PageId;
  label: string;
  section: "operations" | "governance";
  icon: typeof LayoutDashboard;
}> = [
  { id: "overview", label: "Overview", section: "operations", icon: LayoutDashboard },
  { id: "monitoring", label: "Live Monitoring", section: "operations", icon: Activity },
  { id: "violations", label: "Violation Center", section: "operations", icon: ShieldAlert },
  { id: "inspector", label: "Call Inspector", section: "operations", icon: Search },
  { id: "policies", label: "Policy Manager", section: "governance", icon: BookOpenCheck },
  { id: "health", label: "System Health", section: "governance", icon: HeartPulse },
];

export function App() {
  const [page, setPage] = useState<PageId>("overview");
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [ingestOpen, setIngestOpen] = useState(false);
  const [demoNoticeDismissed, setDemoNoticeDismissed] = useState(false);
  const [authModalOpen, setAuthModalOpen] = useState<boolean>(false);
  const [authError, setAuthError] = useState<string | null>(null);
  const [toastNotice, setToastNotice] = useState<string | null>(null);

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [metrics, setMetrics] = useState<OverviewMetrics | null>(null);
  const [calls, setCalls] = useState<CallSummary[]>([]);
  const [recentAudits, setRecentAudits] = useState<AuditRunDetail[]>([]);
  const [escalations, setEscalations] = useState<EscalationRecord[]>([]);
  const [jobs, setJobs] = useState<ProcessingJob[]>([]);
  const [selectedCallId, setSelectedCallId] = useState<string | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [autoRefresh, setAutoRefresh] = useState(true);

  const refreshCoreData = useCallback(async () => {
    setError(null);
    let openAccess = true;
    try {
      const h = await apiClient.getHealth();
      setHealth(h);
      openAccess = Boolean(h.open_access);
      if (openAccess && isDemoMode()) {
        setDemoMode(false);
      }
    } catch {
      // Backend health check failed; let subsequent calls surface actionable status
    }

    if (!openAccess && !getOperatorApiKey()) {
      setLoading(false);
      setAuthModalOpen(true);
      return;
    }

    try {
      const [m, cRes, aRes, eRes, jRes] = await Promise.all([
        apiClient.getOverviewMetrics(),
        apiClient.listCalls({ limit: 100 }),
        apiClient.listAudits(12),
        apiClient.listEscalations(),
        apiClient.listJobs(60),
      ]);
      setMetrics(m);
      setCalls(cRes.items);
      setRecentAudits(aRes.items);
      setEscalations(eRes.items);
      setJobs(jRes.items);
      setAuthModalOpen(false);
      setAuthError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setAuthError(getOperatorApiKey() ? "Invalid or expired API key." : "API key required by server RBAC configuration.");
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

  const hasActiveJobs = jobs.some((j) =>
    ["UPLOADED", "QUEUED", "TRANSCRIBING", "TRANSCRIBED", "AUDITING"].includes(j.stage)
  );

  useEffect(() => {
    if (!autoRefresh || authModalOpen) return;
    const intervalMs = hasActiveJobs ? 1500 : 5000;
    const timer = window.setInterval(() => {
      void refreshCoreData();
    }, intervalMs);
    return () => window.clearInterval(timer);
  }, [autoRefresh, authModalOpen, hasActiveJobs, refreshCoreData]);

  const handleInspectCall = (callId: string) => {
    setSelectedCallId(callId);
    setPage("inspector");
    setMobileNavOpen(false);
  };

  const handleRetryCall = async (callId: string) => {
    try {
      await apiClient.retryCall(callId);
      setToastNotice(`Re-queued call ${callId} for background processing.`);
      await refreshCoreData();
    } catch (err) {
      setToastNotice(err instanceof ApiError ? err.detail : "Failed to retry processing job.");
    }
  };

  const handleSubmitKey = (key: string) => {
    setDemoMode(false);
    setOperatorApiKey(key);
    setAuthError(null);
    setSelectedCallId(null);
    setLoading(true);
    void refreshCoreData();
  };

  const handleClearKey = () => {
    setOperatorApiKey("");
    setDemoMode(false);
    setMetrics(null);
    setCalls([]);
    setRecentAudits([]);
    setEscalations([]);
    setJobs([]);
    setAuthModalOpen(true);
  };

  const renderNavSection = (title: string, section: "operations" | "governance") => (
    <div className="space-y-0.5">
      <div className="px-2.5 pb-1 pt-2 font-mono text-[10px] font-medium uppercase tracking-[0.08em] text-[#98A2B3]">
        {title}
      </div>
      {NAV_ITEMS.filter((item) => item.section === section).map((item) => {
        const Icon = item.icon;
        const active = page === item.id;
        return (
          <button
            key={item.id}
            onClick={() => {
              setPage(item.id);
              setMobileNavOpen(false);
            }}
            className={cn(
              "flex w-full items-center gap-2.5 rounded-md px-2.5 py-1.5 text-[13px] font-medium transition",
              active
                ? "border border-[#E4E7EC] bg-white text-[#0F172A] shadow-2xs"
                : "border border-transparent text-[#475467] hover:bg-[#F1F3F6] hover:text-[#0F172A]"
            )}
          >
            <Icon className={cn("h-3.5 w-3.5", active ? "text-[#2563EB]" : "text-[#667085]")} />
            {item.label}
          </button>
        );
      })}
    </div>
  );

  return (
    <div className="flex min-h-screen bg-[#F6F7F9] text-[#0F172A]">
      {/* Left Navigation Rail */}
      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-40 flex w-[228px] shrink-0 flex-col border-r border-[#E4E7EC] bg-[#FBFBFC] transition-transform lg:static lg:translate-x-0",
          mobileNavOpen ? "translate-x-0" : "-translate-x-full"
        )}
      >
        <div className="flex h-12 items-center justify-between border-b border-[#E4E7EC] px-4">
          <div className="flex items-center gap-2">
            <div className="flex h-6 w-6 items-center justify-center rounded bg-[#0F172A] text-white">
              <ShieldCheck className="h-3.5 w-3.5" />
            </div>
            <span className="text-[13px] font-semibold tracking-tight text-[#0F172A]">
              VoiceGuard AI
            </span>
          </div>
          <button
            onClick={() => setMobileNavOpen(false)}
            className="text-[#667085] hover:text-[#0F172A] lg:hidden"
            aria-label="Close navigation"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <nav className="flex-1 space-y-3 overflow-y-auto px-2.5 py-3">
          {renderNavSection("Operations", "operations")}
          {renderNavSection("Governance", "governance")}
        </nav>

        <div className="space-y-2 border-t border-[#E4E7EC] bg-white p-3 text-xs">
          <div className="flex items-center justify-between">
            <span className="font-mono text-[10px] uppercase tracking-[0.06em] text-[#667085]">
              Access Mode
            </span>
            <StatusBadge
              value={health?.open_access ? "healthy" : health?.status ?? "UNKNOWN"}
              label={health?.open_access ? "OPEN DEMO" : health?.status ?? "RBAC"}
            />
          </div>
          {health?.open_access ? (
            <p className="text-[11px] leading-snug text-[#667085]">
              Public demo workspace — no credentials required. Do not upload confidential data.
            </p>
          ) : (
            <>
              <button
                onClick={() => setAuthModalOpen(true)}
                className="flex w-full items-center justify-center gap-1.5 rounded-md border border-[#D0D5DD] bg-white py-1.5 text-[11px] font-medium text-[#344054] transition hover:bg-[#F9FAFB]"
              >
                <KeyRound className="h-3 w-3 text-[#2563EB]" />
                {getOperatorApiKey() ? "Switch API Key" : "Enter API Key"}
              </button>
              {getOperatorApiKey() && (
                <button
                  onClick={handleClearKey}
                  className="w-full text-center text-[11px] text-[#667085] hover:text-[#0F172A]"
                >
                  Lock Session
                </button>
              )}
            </>
          )}
        </div>
      </aside>

      {/* Main Workspace */}
      <div className="flex min-w-0 flex-1 flex-col">
        {health?.open_access && !demoNoticeDismissed && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E4E7EC] bg-[#FBFBFC] px-4 py-1.5 text-[11px] text-[#475467] sm:px-6">
            <div className="flex items-center gap-2">
              <span className="h-1.5 w-1.5 rounded-full bg-[#059669]" />
              <span>
                <strong className="font-semibold text-[#0F172A]">Open-Access Demo:</strong>{" "}
                Upload WAV/MP3 recordings, transcribe with Faster-Whisper, and run Gemini + invariant audits without login. For demonstration only — do not submit confidential customer recordings.
              </span>
            </div>
            <button
              type="button"
              onClick={() => setDemoNoticeDismissed(true)}
              className="text-[#667085] hover:text-[#0F172A]"
              aria-label="Dismiss demo notice"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        <header className="sticky top-0 z-30 flex h-12 items-center justify-between border-b border-[#E4E7EC] bg-white px-4 sm:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <button
              onClick={() => setMobileNavOpen(true)}
              className="rounded border border-[#D0D5DD] p-1 text-[#344054] lg:hidden"
              aria-label="Open menu"
            >
              <Menu className="h-4 w-4" />
            </button>
            <div className="flex min-w-0 items-center gap-2">
              <span className="truncate text-[13px] font-medium text-[#667085]">
                VoiceGuard <span className="mx-1 text-[#D0D5DD]">/</span>{" "}
                <span className="font-semibold text-[#0F172A]">
                  {NAV_ITEMS.find((n) => n.id === page)?.label}
                </span>
              </span>
              {health?.open_access && (
                <span className="hidden whitespace-nowrap rounded border border-[#A7F3D0] bg-[#ECFDF5] px-1.5 py-0.5 font-mono text-[10px] font-medium text-[#065F46] sm:inline-flex">
                  OPEN ACCESS
                </span>
              )}
            </div>
          </div>

          <button
            type="button"
            onClick={() => setIngestOpen(true)}
            title="Ingest WAV/MP3 audio or transcript"
            className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-md bg-[#0F172A] px-3 py-1.5 text-xs font-medium text-white transition hover:bg-[#1E293B]"
          >
            <Upload className="h-3.5 w-3.5" />
            Ingest Call
          </button>
        </header>

        {toastNotice && (
          <div className="mx-4 mt-3 flex items-center justify-between rounded-md border border-[#BFDBFE] bg-[#EFF6FF] px-3.5 py-2 text-xs text-[#1E40AF] sm:mx-6">
            <span>{toastNotice}</span>
            <button onClick={() => setToastNotice(null)} className="text-[#1E40AF] hover:text-[#0F172A]">
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-5 sm:px-6">
          {page === "overview" && (
            <OverviewPage
              metrics={metrics}
              recentAudits={recentAudits}
              escalations={escalations}
              loading={loading}
              error={error}
              demoMode={false}
              onRetry={() => void refreshCoreData()}
              onInspectCall={handleInspectCall}
              onOpenIngest={() => setIngestOpen(true)}
              onNavigateViolations={() => setPage("violations")}
            />
          )}

          {page === "monitoring" && (
            <LiveMonitoringPage
              calls={calls}
              jobs={jobs}
              metrics={metrics}
              loading={loading}
              error={error}
              demoMode={false}
              autoRefresh={autoRefresh}
              hasActiveJobs={hasActiveJobs}
              onToggleAutoRefresh={() => setAutoRefresh((prev) => !prev)}
              onRefresh={() => void refreshCoreData()}
              onInspectCall={handleInspectCall}
              onRetryCall={(callId) => void handleRetryCall(callId)}
              onOpenIngest={() => setIngestOpen(true)}
            />
          )}

          {page === "violations" && (
            <ViolationCenterPage
              demoMode={false}
              onInspectCall={handleInspectCall}
              onDataChanged={() => void refreshCoreData()}
            />
          )}

          {page === "inspector" && (
            <CallInspectorPage
              selectedCallId={selectedCallId}
              calls={calls}
              demoMode={false}
              onSelectCall={(id) => setSelectedCallId(id)}
              onDataChanged={() => void refreshCoreData()}
            />
          )}

          {page === "policies" && <PolicyManagerPage demoMode={false} />}

          {page === "health" && (
            <SystemHealthPage
              health={health}
              metrics={metrics}
              loading={loading}
              error={error}
              demoMode={false}
              onRefresh={() => void refreshCoreData()}
            />
          )}
        </main>
      </div>

      {health?.open_access === false && (
        <AuthGateModal
          open={authModalOpen}
          onClose={getOperatorApiKey() ? () => setAuthModalOpen(false) : undefined}
          onSubmitKey={handleSubmitKey}
          errorMessage={authError}
        />
      )}

      <IngestModal
        open={ingestOpen}
        maxAudioSizeBytes={health?.max_audio_file_size_bytes}
        onClose={() => setIngestOpen(false)}
        onIngested={(callId, wasDuplicate, totalQueued = 1) => {
          void refreshCoreData();
          if (totalQueued > 1) {
            setPage("monitoring");
            setToastNotice(
              `Queued ${totalQueued} audio recordings for concurrent background processing.`
            );
          } else {
            handleInspectCall(callId);
            setToastNotice(
              wasDuplicate
                ? `Idempotency replay: loaded existing call ${callId}.`
                : `Call ${callId} uploaded and queued for processing. Live progress will stream automatically.`
            );
          }
        }}
      />
    </div>
  );
}

export default App;

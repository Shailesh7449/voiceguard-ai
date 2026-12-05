import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Plus, RefreshCw, X } from "lucide-react";
import { EmptyState, ErrorBanner, LoadingState } from "../components/StateViews";
import { StatusBadge } from "../components/StatusBadge";
import { ApiError, apiClient } from "../services/api";
import type { Policy } from "../types/api";

interface PolicyManagerPageProps {
  demoMode: boolean;
}

export function PolicyManagerPage({ demoMode }: PolicyManagerPageProps) {
  const [policies, setPolicies] = useState<Policy[]>([]);
  const [activeOnly, setActiveOnly] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [saving, setSaving] = useState(false);

  const [policyCode, setPolicyCode] = useState("");
  const [version, setVersion] = useState("1.1.0");
  const [name, setName] = useState("");
  const [category, setCategory] = useState("disclosure");
  const [description, setDescription] = useState("");
  const [severityDefault, setSeverityDefault] = useState("High");
  const [weight, setWeight] = useState(20);

  const loadPolicies = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const resp = await apiClient.listPolicies(activeOnly);
      setPolicies(resp.items);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to load compliance policies.");
    } finally {
      setLoading(false);
    }
  }, [activeOnly]);

  useEffect(() => {
    void loadPolicies();
  }, [loadPolicies]);

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setActionError(null);
    try {
      await apiClient.createPolicy({
        policy_code: policyCode.trim(),
        version: version.trim(),
        name: name.trim(),
        category,
        description: description.trim(),
        severity_default: severityDefault,
        weight: Number(weight),
        is_active: true,
      });
      setPolicyCode("");
      setName("");
      setDescription("");
      setShowForm(false);
      await loadPolicies();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.detail : "Failed to create policy.");
    } finally {
      setSaving(false);
    }
  };

  const handleToggle = async (policy: Policy) => {
    setActionError(null);
    try {
      await apiClient.togglePolicy(policy.id, !policy.is_active);
      await loadPolicies();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.detail : "Failed to update policy state.");
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[#E4E7EC] pb-4">
        <div>
          <div className="font-mono text-[10px] font-medium uppercase tracking-[0.08em] text-[#667085]">
            Governance &amp; Rule Versioning
          </div>
          <h1 className="mt-1 text-[20px] font-semibold tracking-tight text-[#0F172A]">
            Compliance Policy Registry
          </h1>
        </div>

        <div className="flex items-center gap-2">
          <label className="inline-flex cursor-pointer items-center gap-2 rounded-md border border-[#D0D5DD] bg-white px-2.5 py-1.5 text-[12px] font-medium text-[#344054]">
            <input
              type="checkbox"
              checked={activeOnly}
              onChange={(e) => setActiveOnly(e.target.checked)}
              className="rounded border-[#D0D5DD] accent-[#0F172A]"
            />
            Active only
          </label>

          <button
            type="button"
            onClick={() => void loadPolicies()}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#D0D5DD] bg-white px-2.5 py-1.5 text-[12px] font-medium text-[#344054] transition hover:bg-[#F9FAFB]"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>

          <button
            type="button"
            disabled={demoMode}
            onClick={() => setShowForm((v) => !v)}
            title={
              demoMode
                ? "Read-only Recruiter Demo Mode. Sign in as Operator to register policies."
                : "Register a new compliance policy version"
            }
            className="inline-flex items-center gap-1.5 rounded-md bg-[#0F172A] px-3 py-1.5 text-[12px] font-medium text-white transition hover:bg-[#1E293B] disabled:cursor-not-allowed disabled:opacity-45"
          >
            {showForm ? <X className="h-3.5 w-3.5" /> : <Plus className="h-3.5 w-3.5" />}
            {showForm ? "Cancel" : "New Policy"}
          </button>
        </div>
      </div>

      {actionError && (
        <ErrorBanner message={actionError} onRetry={() => setActionError(null)} />
      )}

      {showForm && !demoMode && (
        <form
          onSubmit={handleCreate}
          className="space-y-4 rounded-md border border-[#D0D5DD] bg-white p-4 shadow-xs"
        >
          <div className="flex items-center justify-between border-b border-[#EAECF0] pb-2.5">
            <h2 className="text-[13px] font-semibold text-[#0F172A]">
              Register Versioned Policy Rule
            </h2>
            <span className="font-mono text-[11px] text-[#667085]">POST /api/v1/policies</span>
          </div>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
            <input
              type="text"
              required
              value={policyCode}
              onChange={(e) => setPolicyCode(e.target.value)}
              placeholder="Policy Code (e.g. POL-DISC-01)"
              className="rounded border border-[#D0D5DD] bg-white px-3 py-2 font-mono text-[12px] text-[#0F172A] placeholder:text-[#98A2B3] focus:border-[#2563EB] focus:outline-none"
            />
            <input
              type="text"
              required
              value={version}
              onChange={(e) => setVersion(e.target.value)}
              placeholder="Version (e.g. 1.1.0)"
              className="rounded border border-[#D0D5DD] bg-white px-3 py-2 font-mono text-[12px] text-[#0F172A] placeholder:text-[#98A2B3] focus:border-[#2563EB] focus:outline-none"
            />
            <input
              type="text"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Policy Title"
              className="rounded border border-[#D0D5DD] bg-white px-3 py-2 text-[12px] text-[#0F172A] placeholder:text-[#98A2B3] focus:border-[#2563EB] focus:outline-none md:col-span-2"
            />
          </div>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
            <select
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              aria-label="Policy category"
              className="rounded border border-[#D0D5DD] bg-white px-3 py-2 text-[12px] text-[#0F172A] focus:border-[#2563EB] focus:outline-none"
            >
              <option value="privacy">privacy</option>
              <option value="transfer">transfer</option>
              <option value="greeting">greeting</option>
              <option value="disclosure">disclosure</option>
              <option value="de_escalation">de_escalation</option>
            </select>
            <select
              value={severityDefault}
              onChange={(e) => setSeverityDefault(e.target.value)}
              aria-label="Default severity"
              className="rounded border border-[#D0D5DD] bg-white px-3 py-2 text-[12px] text-[#0F172A] focus:border-[#2563EB] focus:outline-none"
            >
              <option value="Critical">Critical</option>
              <option value="High">High</option>
              <option value="Medium">Medium</option>
              <option value="Low">Low</option>
            </select>
            <input
              type="number"
              min={1}
              max={100}
              value={weight}
              onChange={(e) => setWeight(Number(e.target.value))}
              aria-label="Risk weight"
              className="rounded border border-[#D0D5DD] bg-white px-3 py-2 font-mono text-[12px] text-[#0F172A] focus:border-[#2563EB] focus:outline-none"
            />
            <button
              type="submit"
              disabled={saving}
              className="rounded bg-[#0F172A] px-4 py-2 text-[12px] font-medium text-white transition hover:bg-[#1E293B] disabled:opacity-50"
            >
              {saving ? "Saving..." : "Save Policy"}
            </button>
          </div>

          <textarea
            required
            rows={2}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Describe compliance requirements and automated evaluation criteria..."
            className="w-full rounded border border-[#D0D5DD] bg-white px-3 py-2 text-[12px] text-[#0F172A] placeholder:text-[#98A2B3] focus:border-[#2563EB] focus:outline-none"
          />
        </form>
      )}

      <div className="overflow-hidden rounded-md border border-[#E4E7EC] bg-white">
        {loading && policies.length === 0 ? (
          <LoadingState label="Loading versioned policies..." />
        ) : error ? (
          <ErrorBanner message={error} onRetry={() => void loadPolicies()} />
        ) : policies.length === 0 ? (
          <div className="p-6">
            <EmptyState
              title="No policies found"
              description="Seed default compliance policies or register a new versioned policy."
            />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[12px]">
              <thead>
                <tr className="border-b border-[#EAECF0] bg-[#F9FAFB] text-[11px] font-medium text-[#667085]">
                  <th className="px-4 py-2.5 font-medium">Code / Version</th>
                  <th className="px-3 py-2.5 font-medium">Policy Rule Specification</th>
                  <th className="px-3 py-2.5 font-medium">Category</th>
                  <th className="px-3 py-2.5 font-medium">Default Severity</th>
                  <th className="px-3 py-2.5 font-medium">Risk Weight</th>
                  <th className="px-3 py-2.5 font-medium">Enforcement</th>
                  <th className="px-4 py-2.5 text-right font-medium">Toggle</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#EAECF0]">
                {policies.map((policy) => (
                  <tr key={policy.id} className="transition hover:bg-[#F9FAFB]">
                    <td className="px-4 py-3 align-top">
                      <div className="font-mono text-[12px] font-semibold text-[#0F172A]">
                        {policy.policy_code}
                      </div>
                      <div className="mt-0.5 font-mono text-[11px] text-[#667085]">
                        v{policy.version}
                      </div>
                    </td>
                    <td className="max-w-md px-3 py-3 align-top">
                      <div className="font-semibold text-[#0F172A]">{policy.name}</div>
                      <p className="mt-0.5 text-[11px] leading-relaxed text-[#475467]">
                        {policy.description}
                      </p>
                    </td>
                    <td className="px-3 py-3 align-top font-mono text-[11px] text-[#344054]">
                      {policy.category}
                    </td>
                    <td className="px-3 py-3 align-top">
                      <StatusBadge value={policy.severity_default} />
                    </td>
                    <td className="px-3 py-3 align-top">
                      <div className="flex items-center gap-2">
                        <div className="h-1.5 w-16 overflow-hidden rounded-full bg-[#EAECF0]">
                          <div
                            className="h-full bg-[#0F172A]"
                            style={{
                              width: `${Math.min(
                                100,
                                Math.max(
                                  8,
                                  (policy.weight / (policy.weight <= 5 ? 2.5 : 100)) * 100
                                )
                              )}%`,
                            }}
                          />
                        </div>
                        <span className="font-mono text-[11px] font-medium text-[#0F172A] tabular-nums">
                          {policy.weight}
                        </span>
                      </div>
                    </td>
                    <td className="px-3 py-3 align-top">
                      <StatusBadge
                        value={policy.is_active ? "PASS" : "UNKNOWN"}
                        label={policy.is_active ? "Active" : "Disabled"}
                      />
                    </td>
                    <td className="px-4 py-3 text-right align-top">
                      <button
                        type="button"
                        role="switch"
                        aria-checked={policy.is_active}
                        aria-label={`Toggle ${policy.policy_code}`}
                        disabled={demoMode}
                        onClick={() => void handleToggle(policy)}
                        title={
                          demoMode
                            ? "Read-only in Demo Mode"
                            : policy.is_active
                            ? "Disable policy"
                            : "Activate policy"
                        }
                        className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full border transition disabled:cursor-not-allowed disabled:opacity-45 ${
                          policy.is_active
                            ? "border-[#0F172A] bg-[#0F172A]"
                            : "border-[#D0D5DD] bg-[#E4E7EC]"
                        }`}
                      >
                        <span
                          className={`inline-block h-3.5 w-3.5 transform rounded-full bg-white shadow-2xs transition ${
                            policy.is_active ? "translate-x-4" : "translate-x-0.5"
                          }`}
                        />
                      </button>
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

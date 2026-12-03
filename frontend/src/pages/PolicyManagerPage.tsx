import { useEffect, useState } from "react";
import { BookOpenCheck, Plus, Power } from "lucide-react";
import { apiClient, ApiError } from "../services/api";
import { StatusBadge } from "../components/StatusBadge";
import { ErrorBanner, LoadingState } from "../components/StateViews";
import type { Policy } from "../types/api";

export function PolicyManagerPage() {
  const [policies, setPolicies] = useState<Policy[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);

  const [policyCode, setPolicyCode] = useState("POL-008");
  const [version, setVersion] = useState("1.0.0");
  const [name, setName] = useState("");
  const [category, setCategory] = useState("policy_violation");
  const [severityDefault, setSeverityDefault] = useState("High");
  const [weight, setWeight] = useState("1.5");
  const [description, setDescription] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const fetchPolicies = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.listPolicies(false);
      setPolicies(res.items);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to load policies.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void fetchPolicies();
  }, []);

  const handleToggle = async (pol: Policy) => {
    setError(null);
    try {
      await apiClient.togglePolicy(pol.id, !pol.is_active);
      await fetchPolicies();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to update policy state.");
    }
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await apiClient.createPolicy({
        policy_code: policyCode.trim(),
        version: version.trim(),
        name: name.trim(),
        category: category.trim(),
        description: description.trim(),
        severity_default: severityDefault,
        weight: parseFloat(weight) || 1.0,
        is_active: true,
      });
      setName("");
      setDescription("");
      setShowForm(false);
      await fetchPolicies();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to create policy version.");
    } finally {
      setSubmitting(false);
    }
  };

  if (loading && policies.length === 0) {
    return <LoadingState label="Loading versioned policies..." />;
  }

  return (
    <div className="space-y-5">
      {error && <ErrorBanner message={error} onRetry={fetchPolicies} />}

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800/80 bg-[#0D1322] p-4">
        <div className="flex items-center gap-2.5">
          <BookOpenCheck className="h-4 w-4 text-sky-400" />
          <div>
            <h3 className="text-sm font-semibold text-slate-100">
              Compliance Policy Registry ({policies.length})
            </h3>
            <p className="text-xs text-slate-400">
              Versioned rules, risk weights (w_i), and deterministic invariant mappings
            </p>
          </div>
        </div>
        <button
          onClick={() => setShowForm((v) => !v)}
          className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-sky-500"
        >
          <Plus className="h-3.5 w-3.5" />
          New Policy Version
        </button>
      </div>

      {showForm && (
        <form
          onSubmit={handleCreate}
          className="space-y-3 rounded-xl border border-slate-800 bg-[#0D1322] p-4"
        >
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
            <div>
              <label className="block text-[11px] text-slate-400">Policy Code</label>
              <input
                required
                value={policyCode}
                onChange={(e) => setPolicyCode(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-[#070B14] px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="block text-[11px] text-slate-400">Version</label>
              <input
                required
                value={version}
                onChange={(e) => setVersion(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-[#070B14] px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="block text-[11px] text-slate-400">Severity</label>
              <select
                value={severityDefault}
                onChange={(e) => setSeverityDefault(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-[#070B14] px-2.5 py-1.5 text-xs text-slate-100"
              >
                <option value="Critical">Critical</option>
                <option value="High">High</option>
                <option value="Medium">Medium</option>
                <option value="Low">Low</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] text-slate-400">Risk Weight (w_i)</label>
              <input
                type="number"
                step="0.1"
                min="0.1"
                max="10"
                required
                value={weight}
                onChange={(e) => setWeight(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-[#070B14] px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-[11px] text-slate-400">Policy Name</label>
              <input
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Fee Transparency Disclosure"
                className="mt-1 w-full rounded-lg border border-slate-700 bg-[#070B14] px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="block text-[11px] text-slate-400">Category</label>
              <input
                required
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-[#070B14] px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
          </div>

          <div>
            <label className="block text-[11px] text-slate-400">Description</label>
            <textarea
              required
              rows={2}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-[#070B14] p-2.5 text-xs text-slate-100"
            />
          </div>

          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowForm(false)}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50"
            >
              {submitting ? "Saving..." : "Publish Policy"}
            </button>
          </div>
        </form>
      )}

      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        {policies.map((pol) => (
          <div
            key={pol.id}
            className="rounded-xl border border-slate-800/80 bg-[#0D1322] p-4"
          >
            <div className="flex items-start justify-between gap-2">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs font-semibold text-sky-300">
                    {pol.policy_code}
                  </span>
                  <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                    v{pol.version}
                  </span>
                  <StatusBadge value={pol.severity_default} />
                  <span className="text-[11px] text-slate-400 tabular-nums">
                    weight: {pol.weight.toFixed(1)}
                  </span>
                </div>
                <h4 className="mt-1.5 text-sm font-semibold text-slate-100">{pol.name}</h4>
              </div>

              <button
                onClick={() => handleToggle(pol)}
                className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11px] font-medium ${
                  pol.is_active
                    ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                    : "border-slate-700 bg-slate-800 text-slate-400"
                }`}
              >
                <Power className="h-3 w-3" />
                {pol.is_active ? "Active" : "Inactive"}
              </button>
            </div>
            <p className="mt-2 text-xs leading-relaxed text-slate-400">{pol.description}</p>
            <div className="mt-2 text-[11px] text-slate-500">category: {pol.category}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

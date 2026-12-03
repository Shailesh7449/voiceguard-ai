interface StatusBadgeProps {
  value: string;
  size?: "sm" | "md";
}

const STYLE_MAP: Record<string, string> = {
  PASS: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  COMPLETED: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  AUDITED: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  RESOLVED: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  healthy: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  ok: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",

  FAIL: "bg-rose-500/15 text-rose-300 border-rose-500/30",
  FAILED: "bg-rose-500/15 text-rose-300 border-rose-500/30",
  Critical: "bg-rose-500/15 text-rose-300 border-rose-500/35",
  OPEN: "bg-rose-500/15 text-rose-300 border-rose-500/30",

  High: "bg-amber-500/15 text-amber-300 border-amber-500/30",
  REQUIRES_REVIEW: "bg-amber-500/15 text-amber-300 border-amber-500/30",
  ACKNOWLEDGED: "bg-amber-500/15 text-amber-300 border-amber-500/30",
  degraded: "bg-amber-500/15 text-amber-300 border-amber-500/30",

  Medium: "bg-sky-500/15 text-sky-300 border-sky-500/30",
  PROCESSING: "bg-sky-500/15 text-sky-300 border-sky-500/30",
  PENDING: "bg-indigo-500/15 text-indigo-300 border-indigo-500/30",
  INGESTED: "bg-indigo-500/15 text-indigo-300 border-indigo-500/30",

  Low: "bg-slate-500/15 text-slate-300 border-slate-500/30",
  UNKNOWN: "bg-slate-500/15 text-slate-300 border-slate-500/30",
  EMPTY_AUDIO: "bg-slate-500/15 text-slate-300 border-slate-500/30",
  NOT_REQUIRED: "bg-slate-800 text-slate-400 border-slate-700",
};

export function StatusBadge({ value, size = "sm" }: StatusBadgeProps) {
  const cls =
    STYLE_MAP[value] ?? "bg-slate-800 text-slate-300 border-slate-700";
  const pad = size === "sm" ? "px-2 py-0.5 text-[11px]" : "px-2.5 py-1 text-xs";
  return (
    <span
      className={`inline-flex items-center rounded-md border font-medium tracking-wide ${pad} ${cls}`}
    >
      {value}
    </span>
  );
}

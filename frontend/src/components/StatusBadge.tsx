import { cn } from "../lib/cn";

interface StatusBadgeProps {
  value: string;
  label?: string;
  size?: "sm" | "md";
}

const DOT_MAP: Record<string, { dot: string; text: string; ring: string }> = {
  PASS: {
    dot: "bg-[#059669]",
    text: "text-[#065F46]",
    ring: "border-[#A7F3D0] bg-[#ECFDF5]",
  },
  COMPLETED: {
    dot: "bg-[#059669]",
    text: "text-[#065F46]",
    ring: "border-[#A7F3D0] bg-[#ECFDF5]",
  },
  completed: {
    dot: "bg-[#059669]",
    text: "text-[#065F46]",
    ring: "border-[#A7F3D0] bg-[#ECFDF5]",
  },
  AUDITED: {
    dot: "bg-[#059669]",
    text: "text-[#065F46]",
    ring: "border-[#A7F3D0] bg-[#ECFDF5]",
  },
  audited: {
    dot: "bg-[#059669]",
    text: "text-[#065F46]",
    ring: "border-[#A7F3D0] bg-[#ECFDF5]",
  },
  RESOLVED: {
    dot: "bg-[#059669]",
    text: "text-[#065F46]",
    ring: "border-[#A7F3D0] bg-[#ECFDF5]",
  },
  healthy: {
    dot: "bg-[#059669]",
    text: "text-[#065F46]",
    ring: "border-[#A7F3D0] bg-[#ECFDF5]",
  },
  ok: {
    dot: "bg-[#059669]",
    text: "text-[#065F46]",
    ring: "border-[#A7F3D0] bg-[#ECFDF5]",
  },
  transcribed: {
    dot: "bg-[#059669]",
    text: "text-[#065F46]",
    ring: "border-[#A7F3D0] bg-[#ECFDF5]",
  },

  FAIL: {
    dot: "bg-[#DC2626]",
    text: "text-[#991B1B]",
    ring: "border-[#FECACA] bg-[#FEF2F2]",
  },
  FAILED: {
    dot: "bg-[#DC2626]",
    text: "text-[#991B1B]",
    ring: "border-[#FECACA] bg-[#FEF2F2]",
  },
  TRANSCRIPTION_FAILED: {
    dot: "bg-[#DC2626]",
    text: "text-[#991B1B]",
    ring: "border-[#FECACA] bg-[#FEF2F2]",
  },
  AUDIT_FAILED: {
    dot: "bg-[#DC2626]",
    text: "text-[#991B1B]",
    ring: "border-[#FECACA] bg-[#FEF2F2]",
  },
  failed: {
    dot: "bg-[#DC2626]",
    text: "text-[#991B1B]",
    ring: "border-[#FECACA] bg-[#FEF2F2]",
  },
  Critical: {
    dot: "bg-[#DC2626]",
    text: "text-[#991B1B]",
    ring: "border-[#FECACA] bg-[#FEF2F2]",
  },
  OPEN: {
    dot: "bg-[#DC2626]",
    text: "text-[#991B1B]",
    ring: "border-[#FECACA] bg-[#FEF2F2]",
  },

  High: {
    dot: "bg-[#D97706]",
    text: "text-[#92400E]",
    ring: "border-[#FDE68A] bg-[#FFFBEB]",
  },
  REQUIRES_REVIEW: {
    dot: "bg-[#D97706]",
    text: "text-[#92400E]",
    ring: "border-[#FDE68A] bg-[#FFFBEB]",
  },
  requires_review: {
    dot: "bg-[#D97706]",
    text: "text-[#92400E]",
    ring: "border-[#FDE68A] bg-[#FFFBEB]",
  },
  ACKNOWLEDGED: {
    dot: "bg-[#D97706]",
    text: "text-[#92400E]",
    ring: "border-[#FDE68A] bg-[#FFFBEB]",
  },
  degraded: {
    dot: "bg-[#D97706]",
    text: "text-[#92400E]",
    ring: "border-[#FDE68A] bg-[#FFFBEB]",
  },

  Medium: {
    dot: "bg-[#2563EB]",
    text: "text-[#1E40AF]",
    ring: "border-[#BFDBFE] bg-[#EFF6FF]",
  },
  PROCESSING: {
    dot: "bg-[#2563EB]",
    text: "text-[#1E40AF]",
    ring: "border-[#BFDBFE] bg-[#EFF6FF]",
  },
  TRANSCRIBING: {
    dot: "bg-[#2563EB]",
    text: "text-[#1E40AF]",
    ring: "border-[#BFDBFE] bg-[#EFF6FF]",
  },
  AUDITING: {
    dot: "bg-[#2563EB]",
    text: "text-[#1E40AF]",
    ring: "border-[#BFDBFE] bg-[#EFF6FF]",
  },
  TRANSCRIBED: {
    dot: "bg-[#2563EB]",
    text: "text-[#1E40AF]",
    ring: "border-[#BFDBFE] bg-[#EFF6FF]",
  },
  processing: {
    dot: "bg-[#2563EB]",
    text: "text-[#1E40AF]",
    ring: "border-[#BFDBFE] bg-[#EFF6FF]",
  },
  INGESTED: {
    dot: "bg-[#2563EB]",
    text: "text-[#1E40AF]",
    ring: "border-[#BFDBFE] bg-[#EFF6FF]",
  },
  UPLOADED: {
    dot: "bg-[#667085]",
    text: "text-[#344054]",
    ring: "border-[#E4E7EC] bg-[#F9FAFB]",
  },
  QUEUED: {
    dot: "bg-[#D97706]",
    text: "text-[#92400E]",
    ring: "border-[#FDE68A] bg-[#FFFBEB]",
  },

  Low: {
    dot: "bg-[#667085]",
    text: "text-[#344054]",
    ring: "border-[#E4E7EC] bg-[#F9FAFB]",
  },
  PENDING: {
    dot: "bg-[#667085]",
    text: "text-[#344054]",
    ring: "border-[#E4E7EC] bg-[#F9FAFB]",
  },
  pending: {
    dot: "bg-[#667085]",
    text: "text-[#344054]",
    ring: "border-[#E4E7EC] bg-[#F9FAFB]",
  },
  UNKNOWN: {
    dot: "bg-[#667085]",
    text: "text-[#344054]",
    ring: "border-[#E4E7EC] bg-[#F9FAFB]",
  },
  EMPTY_AUDIO: {
    dot: "bg-[#667085]",
    text: "text-[#344054]",
    ring: "border-[#E4E7EC] bg-[#F9FAFB]",
  },
  empty_audio: {
    dot: "bg-[#667085]",
    text: "text-[#344054]",
    ring: "border-[#E4E7EC] bg-[#F9FAFB]",
  },
  NOT_REQUIRED: {
    dot: "bg-[#98A2B3]",
    text: "text-[#475467]",
    ring: "border-[#EAECF0] bg-[#F9FAFB]",
  },
  not_required: {
    dot: "bg-[#98A2B3]",
    text: "text-[#475467]",
    ring: "border-[#EAECF0] bg-[#F9FAFB]",
  },
};

export function StatusBadge({ value, label, size = "sm" }: StatusBadgeProps) {
  const cfg = DOT_MAP[value] ?? {
    dot: "bg-[#667085]",
    text: "text-[#344054]",
    ring: "border-[#E4E7EC] bg-[#F9FAFB]",
  };
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded border font-mono font-medium whitespace-nowrap uppercase tracking-[0.02em]",
        size === "sm" ? "px-1.5 py-0.5 text-[10px]" : "px-2 py-0.5 text-[11px]",
        cfg.ring,
        cfg.text
      )}
    >
      <span className={cn("h-1.5 w-1.5 shrink-0 rounded-full", cfg.dot)} />
      {label ?? value}
    </span>
  );
}

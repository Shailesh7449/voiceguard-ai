import { AlertCircle, Inbox, Loader2, RefreshCw } from "lucide-react";

export function LoadingState({ label = "Loading records..." }: { label?: string }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-md border border-[#E4E7EC] bg-white px-6 py-12 text-center">
      <Loader2 className="h-5 w-5 animate-spin text-[#2563EB]" />
      <p className="mt-2.5 text-xs font-medium text-[#475467]">{label}</p>
    </div>
  );
}

export function ErrorBanner({
  message,
  onRetry,
}: {
  message: string;
  onRetry?: () => void;
}) {
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-xs text-[#991B1B]"
    >
      <div className="flex items-center gap-2.5">
        <AlertCircle className="h-4 w-4 shrink-0 text-[#DC2626]" />
        <span>{message}</span>
      </div>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex items-center gap-1.5 rounded border border-[#FECACA] bg-white px-2.5 py-1 text-[11px] font-medium text-[#991B1B] transition hover:bg-[#FEF2F2]"
        >
          <RefreshCw className="h-3 w-3" />
          Retry
        </button>
      )}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  actionLabel,
  onAction,
}: {
  title: string;
  description: string;
  actionLabel?: string;
  onAction?: () => void;
}) {
  return (
    <div className="flex flex-col items-center justify-center rounded-md border border-dashed border-[#D0D5DD] bg-[#FBFBFC] px-6 py-10 text-center">
      <div className="flex h-9 w-9 items-center justify-center rounded-full border border-[#E4E7EC] bg-white text-[#667085]">
        <Inbox className="h-4 w-4" />
      </div>
      <h3 className="mt-3 text-[13px] font-semibold text-[#0F172A]">{title}</h3>
      <p className="mt-1 max-w-sm text-xs text-[#475467]">{description}</p>
      {actionLabel && onAction && (
        <button
          type="button"
          onClick={onAction}
          className="mt-4 rounded-md bg-[#0F172A] px-3 py-1.5 text-xs font-medium text-white transition hover:bg-[#1E293B]"
        >
          {actionLabel}
        </button>
      )}
    </div>
  );
}

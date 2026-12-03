import { useState } from "react";
import { KeyRound, ShieldCheck } from "lucide-react";

interface AuthGateModalProps {
  open: boolean;
  errorMessage?: string | null;
  onSubmitKey: (apiKey: string) => void;
  onClose?: () => void;
}

export function AuthGateModal({
  open,
  errorMessage,
  onSubmitKey,
  onClose,
}: AuthGateModalProps) {
  const [keyInput, setKeyInput] = useState("");

  if (!open) return null;

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!keyInput.trim()) return;
    onSubmitKey(keyInput.trim());
    setKeyInput("");
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-xs">
      <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-[#0D1322] p-6 shadow-2xl">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-sky-500/15 text-sky-400">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-base font-semibold text-slate-100">Operator Authentication</h2>
            <p className="text-xs text-slate-400">
              Enter your VoiceGuard API key (stored in browser session only).
            </p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="mt-5 space-y-4">
          <div>
            <label className="block text-xs font-medium text-slate-300">API Key</label>
            <div className="relative mt-1.5">
              <KeyRound className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-500" />
              <input
                type="password"
                value={keyInput}
                onChange={(e) => setKeyInput(e.target.value)}
                placeholder="Enter X-API-Key..."
                autoFocus
                className="w-full rounded-lg border border-slate-700 bg-[#070B14] py-2 pl-9 pr-3 text-sm text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
              />
            </div>
          </div>

          {errorMessage && (
            <p className="rounded-lg border border-rose-500/30 bg-rose-950/30 px-3 py-2 text-xs text-rose-200">
              {errorMessage}
            </p>
          )}

          <div className="flex justify-end gap-2">
            {onClose && (
              <button
                type="button"
                onClick={onClose}
                className="rounded-lg border border-slate-700 px-3.5 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800"
              >
                Cancel
              </button>
            )}
            <button
              type="submit"
              className="rounded-lg bg-sky-600 px-4 py-2 text-xs font-medium text-white hover:bg-sky-500"
            >
              Unlock Console
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

import * as Dialog from "@radix-ui/react-dialog";
import { KeyRound, Lock, ShieldCheck } from "lucide-react";
import { useState, type FormEvent } from "react";

interface AuthGateModalProps {
  open: boolean;
  onClose?: () => void;
  onSubmitKey: (apiKey: string) => void;
  errorMessage?: string | null;
}

export function AuthGateModal({
  open,
  onClose,
  onSubmitKey,
  errorMessage,
}: AuthGateModalProps) {
  const [keyInput, setKeyInput] = useState("");

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (keyInput.trim()) {
      onSubmitKey(keyInput.trim());
    }
  };

  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        if (!next && onClose) onClose();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-[#0F172A]/40 backdrop-blur-[2px]" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-50 w-[94vw] max-w-md -translate-x-1/2 -translate-y-1/2 overflow-hidden rounded-lg border border-[#D0D5DD] bg-white shadow-2xl focus:outline-none">
          <div className="flex items-center justify-between border-b border-[#E4E7EC] bg-[#FBFBFC] px-5 py-3.5">
            <div className="flex items-center gap-2.5">
              <div className="flex h-7 w-7 items-center justify-center rounded-md bg-[#0F172A] text-white">
                <ShieldCheck className="h-4 w-4" />
              </div>
              <div>
                <Dialog.Title className="text-[14px] font-semibold tracking-tight text-[#0F172A]">
                  API Authentication Required
                </Dialog.Title>
                <Dialog.Description className="text-[11px] text-[#667085]">
                  This server instance has RBAC enabled (API_AUTH_ENABLED=true)
                </Dialog.Description>
              </div>
            </div>
            <Lock className="h-4 w-4 text-[#667085]" />
          </div>

          <form onSubmit={handleSubmit} className="space-y-4 p-5">
            <div>
              <label
                htmlFor="operator-api-key"
                className="block text-[11px] font-semibold text-[#344054]"
              >
                API Key
              </label>
              <div className="relative mt-1.5">
                <KeyRound className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-[#667085]" />
                <input
                  id="operator-api-key"
                  type="password"
                  value={keyInput}
                  onChange={(e) => setKeyInput(e.target.value)}
                  placeholder="Enter X-API-Key (session-scoped)..."
                  className="w-full rounded-md border border-[#D0D5DD] bg-white py-2 pl-8 pr-3 font-mono text-xs text-[#0F172A] placeholder:font-sans placeholder:text-[#98A2B3] focus:border-[#2563EB] focus:outline-none focus:ring-2 focus:ring-[#2563EB]/15"
                />
              </div>
            </div>

            {errorMessage && (
              <p className="rounded border border-[#FECACA] bg-[#FEF2F2] px-2.5 py-1.5 text-xs text-[#991B1B]">
                {errorMessage}
              </p>
            )}

            <div className="flex items-center justify-end gap-2 border-t border-[#EAECF0] pt-3">
              {onClose && (
                <Dialog.Close asChild>
                  <button
                    type="button"
                    className="rounded-md border border-[#D0D5DD] bg-white px-3 py-1.5 text-xs font-medium text-[#344054] hover:bg-[#F9FAFB]"
                  >
                    Cancel
                  </button>
                </Dialog.Close>
              )}
              <button
                type="submit"
                className="rounded-md bg-[#0F172A] px-3.5 py-1.5 text-xs font-semibold text-white transition hover:bg-[#1E293B]"
              >
                Connect Session
              </button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

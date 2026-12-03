import { useState } from "react";
import { FileAudio, FileText, Loader2, Upload, X } from "lucide-react";
import { apiClient, ApiError } from "../services/api";

interface IngestModalProps {
  open: boolean;
  onClose: () => void;
  onIngested: (callId: string) => void;
}

export function IngestModal({ open, onClose, onIngested }: IngestModalProps) {
  const [mode, setMode] = useState<"audio" | "transcript">("audio");
  const [file, setFile] = useState<File | null>(null);
  const [transcriptText, setTranscriptText] = useState("");
  const [agentId, setAgentId] = useState("");
  const [externalId, setExternalId] = useState("");
  const [idempotencyKey, setIdempotencyKey] = useState("");
  const [autoAudit, setAutoAudit] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      let created;
      if (mode === "audio") {
        if (!file) {
          setError("Select a .wav or .mp3 recording to upload.");
          setSubmitting(false);
          return;
        }
        created = await apiClient.ingestAudio({
          file,
          agent_id: agentId.trim() || undefined,
          external_call_id: externalId.trim() || undefined,
          idempotency_key: idempotencyKey.trim() || undefined,
          language: "en",
        });
      } else {
        if (!transcriptText.trim()) {
          setError("Enter transcript text to ingest.");
          setSubmitting(false);
          return;
        }
        created = await apiClient.ingestTranscript({
          transcript_text: transcriptText.trim(),
          agent_id: agentId.trim() || undefined,
          external_call_id: externalId.trim() || undefined,
          idempotency_key: idempotencyKey.trim() || undefined,
        });
      }

      if (autoAudit) {
        await apiClient.triggerAudit(created.id, false);
      }

      setFile(null);
      setTranscriptText("");
      setExternalId("");
      setIdempotencyKey("");
      onIngested(created.id);
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to ingest call.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-xs">
      <div className="w-full max-w-xl rounded-2xl border border-slate-800 bg-[#0D1322] shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-800 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <Upload className="h-4 w-4 text-sky-400" />
            <h2 className="text-sm font-semibold text-slate-100">Ingest Voice Call or Transcript</h2>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-200"
            aria-label="Close modal"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 p-5">
          <div className="grid grid-cols-2 gap-2 rounded-lg bg-[#070B14] p-1">
            <button
              type="button"
              onClick={() => setMode("audio")}
              className={`flex items-center justify-center gap-2 rounded-md py-2 text-xs font-medium transition ${
                mode === "audio"
                  ? "bg-sky-600 text-white"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <FileAudio className="h-3.5 w-3.5" />
              Audio Upload (WAV/MP3)
            </button>
            <button
              type="button"
              onClick={() => setMode("transcript")}
              className={`flex items-center justify-center gap-2 rounded-md py-2 text-xs font-medium transition ${
                mode === "transcript"
                  ? "bg-sky-600 text-white"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <FileText className="h-3.5 w-3.5" />
              Transcript Text
            </button>
          </div>

          {mode === "audio" ? (
            <div>
              <label className="block text-xs font-medium text-slate-300">
                Audio Recording (.wav or .mp3)
              </label>
              <input
                type="file"
                accept=".wav,.mp3,audio/wav,audio/mpeg"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                className="mt-1.5 block w-full rounded-lg border border-slate-700 bg-[#070B14] px-3 py-2 text-xs text-slate-200 file:mr-3 file:rounded-md file:border-0 file:bg-slate-800 file:px-3 file:py-1 file:text-xs file:text-slate-200 hover:file:bg-slate-700"
              />
            </div>
          ) : (
            <div>
              <label className="block text-xs font-medium text-slate-300">
                Conversation Transcript (use &quot;Agent:&quot; / &quot;Customer:&quot; prefixes if known)
              </label>
              <textarea
                rows={5}
                value={transcriptText}
                onChange={(e) => setTranscriptText(e.target.value)}
                placeholder={"Agent: Hello, this call is recorded. Do you consent?\nCustomer: Yes, I consent."}
                className="mt-1.5 w-full rounded-lg border border-slate-700 bg-[#070B14] p-3 font-mono text-xs text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
              />
            </div>
          )}

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div>
              <label className="block text-[11px] font-medium text-slate-400">External Call ID</label>
              <input
                type="text"
                value={externalId}
                onChange={(e) => setExternalId(e.target.value)}
                placeholder="EXT-1042"
                className="mt-1 w-full rounded-lg border border-slate-700 bg-[#070B14] px-2.5 py-1.5 text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-[11px] font-medium text-slate-400">Voice Agent ID</label>
              <input
                type="text"
                value={agentId}
                onChange={(e) => setAgentId(e.target.value)}
                placeholder="voice-agent-01"
                className="mt-1 w-full rounded-lg border border-slate-700 bg-[#070B14] px-2.5 py-1.5 text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-[11px] font-medium text-slate-400">Idempotency Key</label>
              <input
                type="text"
                value={idempotencyKey}
                onChange={(e) => setIdempotencyKey(e.target.value)}
                placeholder="optional-dedup-key"
                className="mt-1 w-full rounded-lg border border-slate-700 bg-[#070B14] px-2.5 py-1.5 text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
              />
            </div>
          </div>

          <label className="flex items-center gap-2 text-xs text-slate-300">
            <input
              type="checkbox"
              checked={autoAudit}
              onChange={(e) => setAutoAudit(e.target.checked)}
              className="rounded border-slate-600 bg-slate-900 text-sky-500"
            />
            Run safety &amp; invariant audit immediately after ingestion
          </label>

          {error && (
            <div className="rounded-lg border border-rose-500/30 bg-rose-950/40 px-3 py-2 text-xs text-rose-200">
              {error}
            </div>
          )}

          <div className="flex justify-end gap-2 border-t border-slate-800 pt-3">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-700 px-3.5 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex items-center gap-2 rounded-lg bg-sky-600 px-4 py-2 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50"
            >
              {submitting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {submitting ? "Processing..." : autoAudit ? "Ingest & Audit" : "Ingest Call"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

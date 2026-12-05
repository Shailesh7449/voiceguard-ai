import * as Dialog from "@radix-ui/react-dialog";
import { FileAudio, FileText, Loader2, X } from "lucide-react";
import { useState, type FormEvent } from "react";
import { ApiError, apiClient } from "../services/api";

interface IngestModalProps {
  open: boolean;
  maxAudioSizeBytes?: number;
  onClose: () => void;
  onIngested: (callId: string, wasDuplicate?: boolean, totalQueued?: number) => void;
}

const DEFAULT_MAX_FILE_SIZE_BYTES = 104_857_600;

export function IngestModal({
  open,
  maxAudioSizeBytes = DEFAULT_MAX_FILE_SIZE_BYTES,
  onClose,
  onIngested,
}: IngestModalProps) {
  const [mode, setMode] = useState<"audio" | "transcript">("audio");
  const [files, setFiles] = useState<File[]>([]);
  const [transcriptText, setTranscriptText] = useState("");
  const [externalId, setExternalId] = useState("");
  const [agentId, setAgentId] = useState("");
  const [idempotencyKey, setIdempotencyKey] = useState("");
  const [autoAudit, setAutoAudit] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [uploadStats, setUploadStats] = useState<{
    loaded: number;
    total: number;
    pct: number | null;
  } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleFilesChange = (selectedList: FileList | null) => {
    setError(null);
    setUploadStats(null);
    if (!selectedList || selectedList.length === 0) {
      setFiles([]);
      return;
    }
    const maxMb = (maxAudioSizeBytes / 1_048_576).toFixed(0);
    const valid: File[] = [];
    for (const selected of Array.from(selectedList)) {
      const lower = selected.name.toLowerCase();
      if (!lower.endsWith(".wav") && !lower.endsWith(".mp3")) {
        setError(`Unsupported file '${selected.name}': only .wav and .mp3 files are supported.`);
        setFiles([]);
        return;
      }
      if (selected.size === 0) {
        setError(`Selected file '${selected.name}' is empty (0 bytes).`);
        setFiles([]);
        return;
      }
      if (selected.size > maxAudioSizeBytes) {
        setError(`File '${selected.name}' exceeds the ${maxMb} MB maximum upload limit.`);
        setFiles([]);
        return;
      }
      valid.push(selected);
    }
    setFiles(valid);
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);

    if (mode === "audio" && files.length === 0) {
      setError("Select one or more .wav or .mp3 recordings to upload.");
      return;
    }
    if (mode === "transcript" && !transcriptText.trim()) {
      setError("Paste conversation transcript lines before submitting.");
      return;
    }

    setSubmitting(true);
    try {
      if (mode === "audio") {
        const loadedPerFile = new Array<number>(files.length).fill(0);
        const totalPerFile = files.map((f) => f.size);
        const totalBytes = totalPerFile.reduce((acc, v) => acc + v, 0);
        setUploadStats({ loaded: 0, total: totalBytes, pct: totalBytes > 0 ? 0 : null });

        const createdCalls = await Promise.all(
          files.map((selectedFile, idx) =>
            apiClient.ingestAudio({
              file: selectedFile,
              external_call_id:
                files.length === 1
                  ? externalId.trim() || undefined
                  : externalId.trim()
                  ? `${externalId.trim()}-${idx + 1}`
                  : selectedFile.name.replace(/\.[^.]+$/, ""),
              agent_id: agentId.trim() || undefined,
              idempotency_key:
                files.length === 1
                  ? idempotencyKey.trim() || undefined
                  : idempotencyKey.trim()
                  ? `${idempotencyKey.trim()}-${idx + 1}`
                  : undefined,
              auto_process: autoAudit,
              onUploadProgress: (loadedBytes, _fileTotal, pct) => {
                loadedPerFile[idx] = loadedBytes;
                const sumLoaded = loadedPerFile.reduce((acc, v) => acc + v, 0);
                const computedPct =
                  pct === null || totalBytes <= 0
                    ? null
                    : Math.max(0, Math.min(100, Math.round((sumLoaded / totalBytes) * 100)));
                setUploadStats({ loaded: sumLoaded, total: totalBytes, pct: computedPct });
              },
            })
          )
        );
        const first = createdCalls[0];
        const anyDuplicate = createdCalls.some((c) => c.duplicate);
        setFiles([]);
        setUploadStats(null);
        setExternalId("");
        setAgentId("");
        setIdempotencyKey("");
        onIngested(first.id, anyDuplicate, createdCalls.length);
        onClose();
      } else {
        const created = await apiClient.ingestTranscript({
          transcript_text: transcriptText.trim(),
          external_call_id: externalId.trim() || undefined,
          agent_id: agentId.trim() || undefined,
          idempotency_key: idempotencyKey.trim() || undefined,
          auto_process: autoAudit,
        });
        setTranscriptText("");
        setExternalId("");
        setAgentId("");
        setIdempotencyKey("");
        onIngested(created.id, created.duplicate, 1);
        onClose();
      }
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.detail
          : "Call ingestion failed. Check backend logs."
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-[#0F172A]/40 backdrop-blur-[2px]" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-50 w-[94vw] max-w-xl -translate-x-1/2 -translate-y-1/2 rounded-lg border border-[#D0D5DD] bg-white shadow-2xl focus:outline-none">
          <div className="flex items-center justify-between border-b border-[#E4E7EC] bg-[#FBFBFC] px-5 py-3.5">
            <Dialog.Title className="text-[14px] font-semibold text-[#0F172A]">
              Ingest Call for Compliance Audit
            </Dialog.Title>
            <Dialog.Close asChild>
              <button
                type="button"
                className="rounded p-1 text-[#667085] hover:bg-[#EAECF0] hover:text-[#0F172A]"
                aria-label="Close modal"
              >
                <X className="h-4 w-4" />
              </button>
            </Dialog.Close>
          </div>
          <Dialog.Description className="sr-only">
            Upload WAV or MP3 audio or submit conversation transcript text for safety auditing.
          </Dialog.Description>

          <form onSubmit={handleSubmit} className="space-y-4 p-5">
            <div className="grid grid-cols-2 rounded-md border border-[#E4E7EC] bg-[#F6F7F9] p-0.5">
              <button
                type="button"
                onClick={() => setMode("audio")}
                className={`flex items-center justify-center gap-1.5 rounded py-1.5 text-xs font-medium transition ${
                  mode === "audio"
                    ? "bg-white text-[#0F172A] shadow-xs"
                    : "text-[#475467] hover:text-[#0F172A]"
                }`}
              >
                <FileAudio className="h-3.5 w-3.5 text-[#2563EB]" />
                Audio (WAV / MP3)
              </button>
              <button
                type="button"
                onClick={() => setMode("transcript")}
                className={`flex items-center justify-center gap-1.5 rounded py-1.5 text-xs font-medium transition ${
                  mode === "transcript"
                    ? "bg-white text-[#0F172A] shadow-xs"
                    : "text-[#475467] hover:text-[#0F172A]"
                }`}
              >
                <FileText className="h-3.5 w-3.5 text-[#2563EB]" />
                Transcript Text
              </button>
            </div>

            {mode === "audio" ? (
              <div>
                <label className="block text-xs font-medium text-[#344054]">
                  Audio File(s) (.wav or .mp3, max {(maxAudioSizeBytes / 1_048_576).toFixed(0)} MB each · concurrent queue supported)
                </label>
                <input
                  type="file"
                  multiple
                  accept=".wav,.mp3,audio/wav,audio/mpeg"
                  onChange={(e) => handleFilesChange(e.target.files)}
                  className="mt-1.5 block w-full rounded-md border border-[#D0D5DD] bg-white px-3 py-2 text-xs text-[#0F172A] file:mr-3 file:rounded file:border file:border-[#D0D5DD] file:bg-[#F6F7F9] file:px-2.5 file:py-1 file:text-xs file:font-medium file:text-[#0F172A] hover:file:bg-[#EAECF0]"
                />
                {files.length > 0 && (
                  <div className="mt-1.5 font-mono text-[11px] text-[#475467]">
                    Selected {files.length} file{files.length > 1 ? "s" : ""}:{" "}
                    {files.map((f) => `${f.name} (${(f.size / 1_048_576).toFixed(2)} MB)`).join(", ")}
                  </div>
                )}
              </div>
            ) : (
              <div>
                <label className="block text-xs font-medium text-[#344054]">
                  Transcript Lines (&quot;Agent:&quot; / &quot;Customer:&quot; prefixes optional)
                </label>
                <textarea
                  rows={5}
                  value={transcriptText}
                  onChange={(e) => setTranscriptText(e.target.value)}
                  placeholder={"Agent: Hello, this call is recorded. Do you consent?\nCustomer: Yes, I consent."}
                  className="mt-1.5 w-full rounded-md border border-[#D0D5DD] bg-white p-3 font-mono text-xs text-[#0F172A] placeholder:text-[#98A2B3] focus:border-[#2563EB] focus:outline-none focus:ring-2 focus:ring-[#2563EB]/15"
                />
              </div>
            )}

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div>
                <label className="block text-[11px] font-medium text-[#475467]">
                  External Call ID
                </label>
                <input
                  type="text"
                  value={externalId}
                  onChange={(e) => setExternalId(e.target.value)}
                  placeholder="EXT-1042"
                  className="mt-1 w-full rounded-md border border-[#D0D5DD] bg-white px-2.5 py-1.5 font-mono text-xs text-[#0F172A] focus:border-[#2563EB] focus:outline-none"
                />
              </div>
              <div>
                <label className="block text-[11px] font-medium text-[#475467]">
                  Voice Agent ID
                </label>
                <input
                  type="text"
                  value={agentId}
                  onChange={(e) => setAgentId(e.target.value)}
                  placeholder="voice-agent-01"
                  className="mt-1 w-full rounded-md border border-[#D0D5DD] bg-white px-2.5 py-1.5 font-mono text-xs text-[#0F172A] focus:border-[#2563EB] focus:outline-none"
                />
              </div>
              <div>
                <label className="block text-[11px] font-medium text-[#475467]">
                  Idempotency Key
                </label>
                <input
                  type="text"
                  value={idempotencyKey}
                  onChange={(e) => setIdempotencyKey(e.target.value)}
                  placeholder="optional-dedup-key"
                  className="mt-1 w-full rounded-md border border-[#D0D5DD] bg-white px-2.5 py-1.5 font-mono text-xs text-[#0F172A] focus:border-[#2563EB] focus:outline-none"
                />
              </div>
            </div>

            <label className="flex items-center gap-2 text-xs text-[#344054]">
              <input
                type="checkbox"
                checked={autoAudit}
                onChange={(e) => setAutoAudit(e.target.checked)}
                className="rounded border-[#D0D5DD] text-[#0F172A]"
              />
              Run Faster-Whisper (if audio), Gemini &amp; invariant audit immediately
            </label>

            {submitting && mode === "audio" && uploadStats && (
              <div className="rounded-md border border-[#BFDBFE] bg-[#EFF6FF]/60 p-3">
                <div className="flex items-center justify-between font-mono text-[11px] text-[#1E40AF] tabular-nums">
                  <span>
                    HTTP File Upload:{" "}
                    {uploadStats.pct !== null ? `${uploadStats.pct}%` : "Uploading..."}
                  </span>
                  <span>
                    {(uploadStats.loaded / 1_048_576).toFixed(2)} /{" "}
                    {(uploadStats.total / 1_048_576).toFixed(2)} MB
                  </span>
                </div>
                <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-[#DBEAFE]">
                  <div
                    className="h-full rounded-full bg-[#2563EB] transition-all duration-150"
                    style={{ width: `${uploadStats.pct ?? 25}%` }}
                  />
                </div>
                <p className="mt-1.5 text-[11px] text-[#475467]">
                  Transferring bytes to server storage only. Faster-Whisper transcription &amp; audit queue asynchronously after upload completes.
                </p>
              </div>
            )}

            {error && (
              <div className="rounded border border-[#FECACA] bg-[#FEF2F2] px-3 py-2 text-xs text-[#991B1B]">
                {error}
              </div>
            )}

            <div className="flex justify-end gap-2 border-t border-[#E4E7EC] pt-3">
              <Dialog.Close asChild>
                <button
                  type="button"
                  className="rounded-md border border-[#D0D5DD] bg-white px-3 py-1.5 text-xs font-medium text-[#344054] hover:bg-[#F9FAFB]"
                >
                  Cancel
                </button>
              </Dialog.Close>
              <button
                type="submit"
                disabled={submitting}
                className="inline-flex items-center gap-1.5 rounded-md bg-[#0F172A] px-3.5 py-1.5 text-xs font-medium text-white hover:bg-[#1E293B] disabled:opacity-50"
              >
                {submitting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                {submitting ? "Processing..." : autoAudit ? "Ingest & Audit" : "Ingest Call"}
              </button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

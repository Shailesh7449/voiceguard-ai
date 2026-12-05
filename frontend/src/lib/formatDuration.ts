export function parseUtcIsoMs(isoTimestamp: string | null | undefined): number {
  if (!isoTimestamp) return Number.NaN;
  const trimmed = isoTimestamp.trim();
  const normalized = /([zZ]|[+-]\d{2}:?\d{2})$/.test(trimmed)
    ? trimmed
    : `${trimmed.replace(" ", "T")}Z`;
  return Date.parse(normalized);
}

export function formatClockDuration(totalSeconds: number | null | undefined): string {
  if (totalSeconds === null || totalSeconds === undefined || Number.isNaN(totalSeconds) || totalSeconds < 0) {
    return "--:--";
  }
  const whole = Math.floor(totalSeconds);
  const hrs = Math.floor(whole / 3600);
  const mins = Math.floor((whole % 3600) / 60);
  const secs = whole % 60;
  const pad = (n: number) => String(n).padStart(2, "0");
  return hrs > 0 ? `${pad(hrs)}:${pad(mins)}:${pad(secs)}` : `${pad(mins)}:${pad(secs)}`;
}

export function formatLocalCompletionTime(isoTimestamp: string | null | undefined): string {
  const ms = parseUtcIsoMs(isoTimestamp);
  if (Number.isNaN(ms)) return "Estimate unavailable";
  const dt = new Date(ms);
  try {
    return new Intl.DateTimeFormat(undefined, {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      timeZoneName: "short",
    }).format(dt);
  } catch {
    return dt.toLocaleTimeString();
  }
}

export function computeLiveElapsedSeconds(
  startedAt: string | null | undefined,
  completedAt: string | null | undefined,
  serverElapsed: number | null | undefined,
  nowMs: number
): number | null {
  const startMs = parseUtcIsoMs(startedAt);
  if (Number.isNaN(startMs)) {
    return serverElapsed ?? null;
  }
  const endMs = completedAt ? parseUtcIsoMs(completedAt) : nowMs;
  if (Number.isNaN(endMs)) {
    return serverElapsed ?? null;
  }
  return Math.max(0, (endMs - startMs) / 1000);
}

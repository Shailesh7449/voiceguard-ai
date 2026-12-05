import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { FileAudio, Pause, Play, RotateCcw, RotateCw } from "lucide-react";
import { StatusBadge } from "./StatusBadge";
import type { FraudFinding, Violation } from "../types/api";

interface AudioWaveformTimelineProps {
  audioUrl: string;
  filename: string;
  durationHint: number | null;
  lowQuality: boolean;
  violations: Violation[];
  fraudFindings?: FraudFinding[];
  externalSeek?: { time: number; seq: number } | null;
  onTimeChange?: (seconds: number) => void;
}

const BAR_COUNT = 112;
const RATES = [1, 1.25, 1.5] as const;

function formatClock(sec: number): string {
  if (!Number.isFinite(sec) || sec < 0) return "00:00.0";
  const mins = Math.floor(sec / 60);
  const rem = sec % 60;
  return `${String(mins).padStart(2, "0")}:${rem.toFixed(1).padStart(4, "0")}`;
}

function buildFallbackPeaks(count: number): number[] {
  return Array.from({ length: count }, (_, i) => {
    const wave =
      0.35 +
      0.28 * Math.sin(i * 0.34) +
      0.18 * Math.cos(i * 0.79) +
      0.14 * Math.sin(i * 1.45);
    return Math.min(1, Math.max(0.14, wave));
  });
}

export function AudioWaveformTimeline({
  audioUrl,
  filename,
  durationHint,
  lowQuality,
  violations,
  fraudFindings = [],
  externalSeek,
  onTimeChange,
}: AudioWaveformTimelineProps) {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const trackRef = useRef<HTMLDivElement | null>(null);
  const rafRef = useRef<number | null>(null);

  const [peaks, setPeaks] = useState<number[]>(() => buildFallbackPeaks(BAR_COUNT));
  const [isPlaying, setIsPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState<number>(durationHint ?? 0);
  const [playbackRate, setPlaybackRate] = useState<(typeof RATES)[number]>(1);
  const [hoverPercent, setHoverPercent] = useState<number | null>(null);

  // Decode actual audio buffer amplitudes when blob URL loads
  useEffect(() => {
    let cancelled = false;
    setCurrentTime(0);
    setIsPlaying(false);
    setDuration(durationHint ?? 0);

    async function decodePeaks() {
      try {
        const AudioCtx =
          window.AudioContext ||
          (window as unknown as { webkitAudioContext?: typeof AudioContext })
            .webkitAudioContext;
        if (!AudioCtx) return;

        const resp = await fetch(audioUrl);
        const arrayBuf = await resp.arrayBuffer();
        const ctx = new AudioCtx();
        const decoded = await ctx.decodeAudioData(arrayBuf.slice(0));
        if (cancelled) {
          void ctx.close();
          return;
        }
        const channel = decoded.getChannelData(0);
        const step = Math.max(1, Math.floor(channel.length / BAR_COUNT));
        const nextPeaks: number[] = [];
        let maxPeak = 0.001;
        for (let b = 0; b < BAR_COUNT; b++) {
          const start = b * step;
          const end = Math.min(channel.length, start + step);
          let peak = 0;
          for (let i = start; i < end; i++) {
            const abs = Math.abs(channel[i]);
            if (abs > peak) peak = abs;
          }
          if (peak > maxPeak) maxPeak = peak;
          nextPeaks.push(peak);
        }
        setPeaks(
          nextPeaks.map((p) => Math.max(0.1, Math.min(1, p / maxPeak)))
        );
        if (decoded.duration > 0) {
          setDuration(decoded.duration);
        }
        void ctx.close();
      } catch {
        if (!cancelled) setPeaks(buildFallbackPeaks(BAR_COUNT));
      }
    }

    void decodePeaks();
    return () => {
      cancelled = true;
    };
  }, [audioUrl, durationHint]);

  // 60fps animation frame sync while playing
  useEffect(() => {
    const tick = () => {
      if (audioRef.current) {
        const t = audioRef.current.currentTime;
        setCurrentTime(t);
        onTimeChange?.(t);
      }
      if (isPlaying) {
        rafRef.current = window.requestAnimationFrame(tick);
      }
    };
    if (isPlaying) {
      rafRef.current = window.requestAnimationFrame(tick);
    }
    return () => {
      if (rafRef.current !== null) {
        window.cancelAnimationFrame(rafRef.current);
      }
    };
  }, [isPlaying, onTimeChange]);

  const seekTo = useCallback(
    (seconds: number, autoPlay = false) => {
      const audio = audioRef.current;
      if (!audio) return;
      const effectiveDur =
        Number.isFinite(audio.duration) && audio.duration > 0
          ? audio.duration
          : duration || 1;
      const clamped = Math.max(0, Math.min(effectiveDur, seconds));
      audio.currentTime = clamped;
      setCurrentTime(clamped);
      onTimeChange?.(clamped);
      if (autoPlay) {
        void audio.play().then(() => setIsPlaying(true)).catch(() => {});
      }
    },
    [duration, onTimeChange]
  );

  // External seek triggered by clicking transcript segments or violation chips
  useEffect(() => {
    if (!externalSeek) return;
    seekTo(externalSeek.time, true);
  }, [externalSeek, seekTo]);

  const togglePlay = () => {
    const audio = audioRef.current;
    if (!audio) return;
    if (audio.paused) {
      void audio.play().then(() => setIsPlaying(true)).catch(() => {});
    } else {
      audio.pause();
      setIsPlaying(false);
    }
  };

  const cycleRate = () => {
    const nextIdx = (RATES.indexOf(playbackRate) + 1) % RATES.length;
    const nextRate = RATES[nextIdx];
    setPlaybackRate(nextRate);
    if (audioRef.current) {
      audioRef.current.playbackRate = nextRate;
    }
  };

  const effectiveDuration = duration > 0 ? duration : durationHint ?? 1;
  const progressPct = Math.min(
    100,
    Math.max(0, (currentTime / Math.max(0.01, effectiveDuration)) * 100)
  );

  const markerPins = useMemo(() => {
    const policyPins = violations
      .filter((v) => v.timestamp_seconds !== null)
      .map((v) => ({
        id: v.id,
        code: v.policy_code,
        severity: v.severity,
        time: v.timestamp_seconds!,
        kind: "policy" as const,
        pct: Math.min(
          98.5,
          Math.max(1.5, (v.timestamp_seconds! / Math.max(0.01, effectiveDuration)) * 100)
        ),
      }));
    const fraudPins = fraudFindings
      .filter((f) => f.start_time !== null)
      .map((f) => ({
        id: f.id,
        code: f.category.replace(/_/g, " "),
        severity: f.severity,
        time: f.start_time!,
        kind: "fraud" as const,
        pct: Math.min(
          98.5,
          Math.max(1.5, (f.start_time! / Math.max(0.01, effectiveDuration)) * 100)
        ),
      }));
    return [...fraudPins, ...policyPins];
  }, [violations, fraudFindings, effectiveDuration]);

  return (
    <div className="rounded-md border border-[#E4E7EC] bg-white">
      <audio
        ref={audioRef}
        src={audioUrl}
        preload="metadata"
        onLoadedMetadata={(e) => {
          const d = e.currentTarget.duration;
          if (Number.isFinite(d) && d > 0) setDuration(d);
        }}
        onTimeUpdate={(e) => {
          const t = e.currentTarget.currentTime;
          setCurrentTime(t);
          onTimeChange?.(t);
        }}
        onEnded={() => setIsPlaying(false)}
        onPause={() => setIsPlaying(false)}
        onPlay={() => setIsPlaying(true)}
      />

      {/* Top Transport & File Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#EAECF0] px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={togglePlay}
            aria-label={isPlaying ? "Pause audio" : "Play audio"}
            className="inline-flex h-8 w-8 items-center justify-center rounded-md bg-[#0F172A] text-white transition hover:bg-[#1E293B]"
          >
            {isPlaying ? (
              <Pause className="h-3.5 w-3.5" />
            ) : (
              <Play className="h-3.5 w-3.5 translate-x-[0.5px]" />
            )}
          </button>

          <button
            type="button"
            onClick={() => seekTo(currentTime - 5)}
            aria-label="Skip back 5 seconds"
            className="inline-flex items-center gap-1 rounded border border-[#E4E7EC] bg-[#F9FAFB] px-2 py-1 font-mono text-[11px] text-[#344054] hover:bg-[#F1F3F6]"
          >
            <RotateCcw className="h-3 w-3" />
            5s
          </button>
          <button
            type="button"
            onClick={() => seekTo(currentTime + 5)}
            aria-label="Skip forward 5 seconds"
            className="inline-flex items-center gap-1 rounded border border-[#E4E7EC] bg-[#F9FAFB] px-2 py-1 font-mono text-[11px] text-[#344054] hover:bg-[#F1F3F6]"
          >
            <RotateCw className="h-3 w-3" />
            5s
          </button>

          <button
            type="button"
            onClick={cycleRate}
            className="rounded border border-[#E4E7EC] bg-white px-2 py-1 font-mono text-[11px] font-medium text-[#0F172A] hover:bg-[#F9FAFB] tabular-nums"
          >
            {playbackRate.toFixed(playbackRate === 1 ? 1 : 2)}x
          </button>

          <span className="ml-1 font-mono text-[12px] font-medium text-[#0F172A] tabular-nums">
            {formatClock(currentTime)}{" "}
            <span className="text-[#98A2B3]">/ {formatClock(effectiveDuration)}</span>
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-[12px]">
          <FileAudio className="h-3.5 w-3.5 text-[#2563EB]" />
          <span className="font-mono text-[11px] font-medium text-[#344054]">
            {filename}
          </span>
          {lowQuality && <StatusBadge value="High" label="Low-Quality Signal" />}
        </div>
      </div>

      {/* Interactive Peak Waveform + Violation Event Pins */}
      <div className="px-4 py-3">
        <div
          ref={trackRef}
          role="slider"
          aria-label="Audio timeline scrubber"
          aria-valuemin={0}
          aria-valuemax={Math.round(effectiveDuration)}
          aria-valuenow={Math.round(currentTime)}
          tabIndex={0}
          onClick={(e) => {
            if (!trackRef.current) return;
            const rect = trackRef.current.getBoundingClientRect();
            const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
            seekTo(ratio * effectiveDuration, true);
          }}
          onMouseMove={(e) => {
            if (!trackRef.current) return;
            const rect = trackRef.current.getBoundingClientRect();
            setHoverPercent(
              Math.max(0, Math.min(100, ((e.clientX - rect.left) / rect.width) * 100))
            );
          }}
          onMouseLeave={() => setHoverPercent(null)}
          onKeyDown={(e) => {
            if (e.key === "ArrowRight") seekTo(currentTime + 2);
            if (e.key === "ArrowLeft") seekTo(currentTime - 2);
            if (e.key === " ") {
              e.preventDefault();
              togglePlay();
            }
          }}
          className="relative flex h-14 cursor-pointer select-none items-end gap-[2px] rounded border border-[#EAECF0] bg-[#FBFBFC] px-2 py-2"
        >
          {peaks.map((amp, idx) => {
            const barPct = ((idx + 0.5) / peaks.length) * 100;
            const played = barPct <= progressPct;
            return (
              <div
                key={idx}
                className="flex h-full flex-1 items-center"
              >
                <div
                  className={`w-full rounded-[1px] transition-colors ${
                    played ? "bg-[#0F172A]" : "bg-[#CBD5E1]"
                  }`}
                  style={{ height: `${Math.round(amp * 100)}%` }}
                />
              </div>
            );
          })}

          {/* Cobalt Playhead */}
          <div
            className="pointer-events-none absolute inset-y-0 w-[2px] bg-[#2563EB]"
            style={{ left: `${progressPct}%` }}
          />

          {/* Hover timestamp cursor */}
          {hoverPercent !== null && (
            <div
              className="pointer-events-none absolute inset-y-0 w-px bg-[#98A2B3]"
              style={{ left: `${hoverPercent}%` }}
            >
              <span className="absolute -top-5 -translate-x-1/2 rounded bg-[#0F172A] px-1.5 py-0.5 font-mono text-[10px] text-white tabular-nums">
                {formatClock((hoverPercent / 100) * effectiveDuration)}
              </span>
            </div>
          )}

          {/* Crimson Violation Pins directly on Waveform */}
          {markerPins.map((pin) => (
            <button
              key={pin.id}
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                seekTo(pin.time, true);
              }}
              title={`Jump to ${pin.code} at ${pin.time.toFixed(1)}s`}
              style={{ left: `${pin.pct}%` }}
              className="absolute -bottom-1.5 -translate-x-1/2 rounded-full border border-white bg-[#DC2626] p-1 shadow-xs transition hover:scale-125"
            >
              <span className="sr-only">Jump to {pin.code}</span>
            </button>
          ))}
        </div>

        {/* Clickable Finding Marker Strip */}
        {markerPins.length > 0 && (
          <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
            <span className="font-mono text-[10px] uppercase tracking-[0.06em] text-[#667085]">
              Evidence Pins:
            </span>
            {markerPins.map((pin) => (
              <button
                key={pin.id}
                type="button"
                onClick={() => seekTo(pin.time, true)}
                className="inline-flex items-center gap-1.5 rounded border border-[#FECACA] bg-[#FEF2F2] px-2 py-0.5 font-mono text-[11px] font-medium text-[#991B1B] transition hover:bg-[#FEE2E2] tabular-nums"
              >
                <span className="h-1.5 w-1.5 rounded-full bg-[#DC2626]" />
                T+{pin.time.toFixed(1)}s · {pin.code}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

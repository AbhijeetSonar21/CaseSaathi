"use client";

import * as React from "react";
import { Loader2, Lock, Pause, Play } from "lucide-react";
import { apiFetchBlob, errorMessage } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Button, toast } from "@/components/ui";
import { clock } from "./meta";

export interface AudioHandle {
  /** Jump to a moment (seconds) and play. Loads the recording first if needed. */
  seek: (seconds: number) => void;
}

/**
 * Playback of the stored recording. Only the advocate who recorded the session can play it
 * (the server decides: `canPlay`); everyone else just sees a quiet note.
 */
export const AudioBar = React.forwardRef<
  AudioHandle,
  { consultationId: string; hasAudio: boolean; canPlay: boolean; recordedBy?: string; className?: string }
>(function AudioBar({ consultationId, hasAudio, canPlay, recordedBy, className }, ref) {
  const audioRef = React.useRef<HTMLAudioElement>(null);
  const [url, setUrl] = React.useState<string | null>(null);
  const [loading, setLoading] = React.useState(false);
  const [playing, setPlaying] = React.useState(false);
  const [time, setTime] = React.useState(0);
  const [duration, setDuration] = React.useState(0);
  const pendingSeek = React.useRef<number | null>(null);
  const urlRef = React.useRef<string | null>(null);

  React.useEffect(
    () => () => {
      if (urlRef.current) URL.revokeObjectURL(urlRef.current);
    },
    [],
  );

  const load = React.useCallback(async () => {
    if (urlRef.current || loading) return;
    setLoading(true);
    try {
      const { blob } = await apiFetchBlob(`/api/consultations/${consultationId}/audio`, { timeoutMs: 120_000 });
      const u = URL.createObjectURL(blob);
      urlRef.current = u;
      setUrl(u);
    } catch (err) {
      pendingSeek.current = null;
      toast.error("Couldn't load the recording", {
        description: errorMessage(err),
        action: { label: "Try again", onClick: () => void load() },
      });
    } finally {
      setLoading(false);
    }
  }, [consultationId, loading]);

  const playFrom = React.useCallback((t: number | null) => {
    const el = audioRef.current;
    if (!el) return;
    if (t !== null) el.currentTime = Math.max(0, t);
    void el.play().catch(() => {});
  }, []);

  React.useImperativeHandle(
    ref,
    () => ({
      seek: (t: number) => {
        if (!canPlay || !hasAudio) return;
        if (urlRef.current && audioRef.current) playFrom(t);
        else {
          pendingSeek.current = t;
          void load();
        }
      },
    }),
    [canPlay, hasAudio, load, playFrom],
  );

  if (!hasAudio) return null;

  if (!canPlay) {
    return (
      <p className={cn("flex items-center gap-2 text-xs text-fg-subtle", className)}>
        <Lock className="size-3.5 shrink-0" aria-hidden />
        {recordedBy ? `Only ${recordedBy}, who recorded this session, can play the audio.` : "Only the advocate who recorded this session can play the audio."}
      </p>
    );
  }

  const toggle = () => {
    if (!url) {
      pendingSeek.current = 0;
      void load();
      return;
    }
    const el = audioRef.current;
    if (!el) return;
    if (el.paused) void el.play().catch(() => {});
    else el.pause();
  };

  return (
    <div className={cn("flex items-center gap-3 rounded-lg border border-border bg-surface px-3 py-2 shadow-xs", className)}>
      <Button variant="secondary" size="icon-sm" onClick={toggle} aria-label={playing ? "Pause recording" : "Play recording"} disabled={loading}>
        {loading ? <Loader2 className="animate-spin" /> : playing ? <Pause /> : <Play />}
      </Button>
      <div className="min-w-0 flex-1">
        <input
          type="range"
          min={0}
          max={duration || 1}
          step={0.1}
          value={Math.min(time, duration || 1)}
          disabled={!url}
          aria-label="Position in the recording"
          onChange={(e) => {
            const t = Number(e.target.value);
            setTime(t);
            if (audioRef.current) audioRef.current.currentTime = t;
          }}
          className="h-1.5 w-full cursor-pointer accent-[rgb(var(--primary))] disabled:cursor-default disabled:opacity-50"
        />
      </div>
      <span className="tnum w-[88px] shrink-0 text-right text-xs text-fg-subtle">
        {clock(time)} / {url ? clock(duration) : "--:--"}
      </span>
      {url && (
        // eslint-disable-next-line jsx-a11y/media-has-caption
        <audio
          ref={audioRef}
          src={url}
          preload="metadata"
          onPlay={() => setPlaying(true)}
          onPause={() => setPlaying(false)}
          onEnded={() => setPlaying(false)}
          onTimeUpdate={(e) => setTime(e.currentTarget.currentTime)}
          onLoadedMetadata={(e) => {
            setDuration(Number.isFinite(e.currentTarget.duration) ? e.currentTarget.duration : 0);
            if (pendingSeek.current !== null) {
              const t = pendingSeek.current;
              pendingSeek.current = null;
              playFrom(t);
            }
          }}
          onError={() => toast.error("This recording can't be played in your browser")}
        />
      )}
    </div>
  );
});

"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { getApiBaseUrl, getStoredToken } from "@/lib/api";

/* -------------------------------------------------------------------------- */
/* WAV encoding                                                                */
/* -------------------------------------------------------------------------- */

/** Encode 16-bit PCM samples (as numbers in int16 range) into a mono WAV blob. */
export function encodeWav(samples: ArrayLike<number>, sampleRate = 16000): Blob {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const writeStr = (offset: number, s: string) => {
    for (let i = 0; i < s.length; i++) view.setUint8(offset + i, s.charCodeAt(i));
  };
  writeStr(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, samples.length * 2, true);
  let offset = 44;
  for (let i = 0; i < samples.length; i++) {
    const clamped = Math.max(-32768, Math.min(32767, Math.round(samples[i])));
    view.setInt16(offset, clamped, true);
    offset += 2;
  }
  return new Blob([buffer], { type: "audio/wav" });
}

/** Half a second of silence: used in Demo Mode when no microphone is available. */
export function silentWav(): Blob {
  return encodeWav(new Int16Array(8000), 16000);
}

/* -------------------------------------------------------------------------- */
/* Transcription                                                               */
/* -------------------------------------------------------------------------- */

export type DictationContext =
  | "qa"
  | "fact"
  | "hearing"
  | "task"
  | "summary"
  | "command"
  | "case"
  | "handover"
  | "draft"
  | "note"
  | "edit";

export interface TranscriptionResult {
  text: string;
  original_text?: string;
  translated_text?: string;
  language?: string;
  warning?: string | null;
}

const CASE_PATH = /^\/cases\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?:\/|$)/i;

/** The case id when the user is on a case page, else null. */
export function currentCaseIdFromUrl(): string | null {
  if (typeof window === "undefined") return null;
  return CASE_PATH.exec(window.location.pathname)?.[1] ?? null;
}

export async function transcribeAudio(
  blob: Blob,
  opts: { languageHint?: string; contextHint?: DictationContext; signal?: AbortSignal; caseId?: string | null } = {},
): Promise<TranscriptionResult> {
  const form = new FormData();
  form.append("file", blob, "dictation.wav");
  if (opts.languageHint) form.append("language_hint", opts.languageHint);
  if (opts.contextHint) form.append("context_hint", opts.contextHint);
  // The case being worked on helps recognise its names and places (and keeps sample dictation on topic).
  const caseId = opts.caseId === undefined ? currentCaseIdFromUrl() : opts.caseId;
  if (caseId) form.append("case_id", caseId);
  const token = getStoredToken();
  const res = await fetch(`${getApiBaseUrl()}/api/speech/transcribe`, {
    method: "POST",
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    body: form,
    signal: opts.signal,
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(typeof body?.detail === "string" ? body.detail : "We couldn't transcribe that. Please try again.");
  }
  const data = (await res.json()) as TranscriptionResult;
  return { ...data, text: (data.text || "").trim() };
}

/* -------------------------------------------------------------------------- */
/* Microphone capture hook                                                     */
/* -------------------------------------------------------------------------- */

export type RecorderState = "idle" | "requesting" | "recording" | "processing";

interface UseRecorderOptions {
  /** Called with the recorded WAV when the user stops. */
  onComplete: (wav: Blob, durationSec: number) => void | Promise<void>;
  /** Called when the microphone can't be used (permission/hardware). */
  onUnavailable?: (err: unknown) => void | Promise<void>;
  /** Minimum recording length in seconds before onComplete fires. */
  minSeconds?: number;
  onTooShort?: () => void;
  /** Auto-stop after this many seconds. */
  maxSeconds?: number;
}

/**
 * Records 16 kHz mono PCM from the microphone, exposing a live input level (0..1)
 * and elapsed seconds for UI feedback. Echo cancellation, noise suppression and
 * auto gain are requested from the browser.
 */
export function useRecorder({ onComplete, onUnavailable, minSeconds = 0.6, onTooShort, maxSeconds = 300 }: UseRecorderOptions) {
  const [state, setState] = useState<RecorderState>("idle");
  const [seconds, setSeconds] = useState(0);
  const [level, setLevel] = useState(0);

  const ctxRef = useRef<AudioContext | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const procRef = useRef<ScriptProcessorNode | null>(null);
  const chunksRef = useRef<Int16Array[]>([]);
  const lengthRef = useRef(0);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const startedAtRef = useRef(0);
  const cbRef = useRef({ onComplete, onUnavailable, onTooShort });
  cbRef.current = { onComplete, onUnavailable, onTooShort };

  const teardown = useCallback(() => {
    if (timerRef.current) clearInterval(timerRef.current);
    timerRef.current = null;
    procRef.current?.disconnect();
    procRef.current = null;
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    if (ctxRef.current && ctxRef.current.state !== "closed") ctxRef.current.close().catch(() => {});
    ctxRef.current = null;
    setLevel(0);
  }, []);

  useEffect(() => teardown, [teardown]);

  const stop = useCallback(
    async (opts: { discard?: boolean } = {}) => {
      if (!procRef.current) return;
      const duration = (performance.now() - startedAtRef.current) / 1000;
      teardown();
      const chunks = chunksRef.current;
      const total = lengthRef.current;
      chunksRef.current = [];
      lengthRef.current = 0;
      if (opts.discard) {
        setState("idle");
        return;
      }
      if (duration < minSeconds || total < 16000 * minSeconds * 0.8) {
        setState("idle");
        cbRef.current.onTooShort?.();
        return;
      }
      const merged = new Int16Array(total);
      let off = 0;
      for (const c of chunks) {
        merged.set(c, off);
        off += c.length;
      }
      setState("processing");
      try {
        await cbRef.current.onComplete(encodeWav(merged, 16000), duration);
      } finally {
        setState("idle");
      }
    },
    [minSeconds, teardown],
  );

  const start = useCallback(async () => {
    if (state !== "idle") return;
    setState("requesting");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
      });
      streamRef.current = stream;
      const ctx = new AudioContext({ sampleRate: 16000 });
      if (ctx.state === "suspended") await ctx.resume();
      ctxRef.current = ctx;
      const source = ctx.createMediaStreamSource(stream);
      const proc = ctx.createScriptProcessor(4096, 1, 1);
      const mute = ctx.createGain();
      mute.gain.value = 0;
      chunksRef.current = [];
      lengthRef.current = 0;
      proc.onaudioprocess = (e) => {
        const input = e.inputBuffer.getChannelData(0);
        const out = new Int16Array(input.length);
        let peak = 0;
        for (let i = 0; i < input.length; i++) {
          const s = Math.max(-1, Math.min(1, input[i]));
          out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
          const a = Math.abs(s);
          if (a > peak) peak = a;
        }
        chunksRef.current.push(out);
        lengthRef.current += out.length;
        setLevel((prev) => prev * 0.6 + Math.min(1, peak * 2.2) * 0.4);
      };
      source.connect(proc);
      proc.connect(mute);
      mute.connect(ctx.destination);
      procRef.current = proc;
      startedAtRef.current = performance.now();
      setSeconds(0);
      timerRef.current = setInterval(() => {
        const s = Math.floor((performance.now() - startedAtRef.current) / 1000);
        setSeconds(s);
        if (s >= maxSeconds) void stop();
      }, 250);
      setState("recording");
    } catch (err) {
      teardown();
      setState("idle");
      await cbRef.current.onUnavailable?.(err);
    }
  }, [maxSeconds, state, stop, teardown]);

  const toggle = useCallback(() => (state === "recording" ? stop() : start()), [start, state, stop]);
  const cancel = useCallback(() => stop({ discard: true }), [stop]);

  return { state, seconds, level, start, stop, toggle, cancel, isRecording: state === "recording", isBusy: state === "processing" || state === "requesting" };
}

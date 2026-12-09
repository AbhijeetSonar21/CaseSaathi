"use client";

/**
 * Consultation capture engine.
 *
 * One engine runs at a time, outside React, so a recording survives switching tabs or cases
 * (screens subscribe with useCapture()). It
 *   - takes the microphone (or an uploaded file) and cuts it into parts at natural pauses (< 30 s each),
 *   - streams the parts to the live caption connection, reconnecting on its own,
 *   - falls back to uploading parts one by one if the connection stays down,
 *   - keeps every part on this computer until it is delivered, and never drops one silently,
 *   - asks the server to write the summary when the advocate finishes.
 */

import * as React from "react";
import { apiFetch, ApiError, errorMessage, getStoredToken, getWsBaseUrl } from "@/lib/api";
import { encodeWav } from "@/lib/voice";
import {
  Chunker,
  decodeToMono16k,
  MicError,
  MAX_UPLOAD_BYTES,
  MAX_UPLOAD_SECONDS,
  MicTap,
  openMicrophone,
  pcmToWavBlob,
  stopStream,
  TARGET_RATE,
  type MicFailure,
  type PcmChunk,
} from "./audio";
import { isOffRecordMarker } from "./transcript";
import type { ConsultationDetail, DraftSummary, SegmentItem, SessionType } from "./meta";

export type CapturePhase = "idle" | "preparing" | "capturing" | "paused" | "finishing" | "needs_attention" | "processing" | "done" | "failed";
export type Connection = "connecting" | "open" | "reconnecting" | "slow_route" | "offline";

export interface LiveAlert {
  code: "silence" | "quiet" | "clipping" | "server";
  message: string;
  /** Seconds into the session. */
  at: number;
}

export interface CaptureSnapshot {
  phase: CapturePhase;
  caseId: string | null;
  caseTitle: string;
  consultationId: string | null;
  sessionType: SessionType | null;
  kind: "mic" | "file" | null;
  language: string;
  mic: "none" | "on" | "unavailable";
  micProblem: MicFailure | null;
  connection: Connection;
  seconds: number;
  level: number;
  offRecord: boolean;
  simulating: boolean;
  segments: SegmentItem[];
  alert: LiveAlert | null;
  /** Parts waiting to be delivered. */
  pending: number;
  /** Parts that could not be delivered after several tries. */
  failedParts: number;
  progress: { done: number; total: number } | null;
  error: string | null;
  summary: DraftSummary | null;
  nothingCaptured: boolean;
}

const IDLE: CaptureSnapshot = {
  phase: "idle",
  caseId: null,
  caseTitle: "",
  consultationId: null,
  sessionType: null,
  kind: null,
  language: "en",
  mic: "none",
  micProblem: null,
  connection: "connecting",
  seconds: 0,
  level: 0,
  offRecord: false,
  simulating: false,
  segments: [],
  alert: null,
  pending: 0,
  failedParts: 0,
  progress: null,
  error: null,
  summary: null,
  nothingCaptured: false,
};

export const BUSY_PHASES: CapturePhase[] = ["preparing", "capturing", "paused", "finishing", "needs_attention", "processing"];
export const isBusyPhase = (p: CapturePhase) => BUSY_PHASES.includes(p);

export const ALERT_COPY = {
  silence: "We can't hear anyone. Check that the microphone is on and close to the people speaking.",
  quiet: "The voice is very quiet. Move the microphone closer to the speaker.",
  clipping: "The sound is too loud and may be distorted. Move the microphone back a little.",
} as const;

export interface StartOptions {
  caseId: string;
  caseTitle: string;
  consultationId: string;
  sessionType: SessionType;
  /** Language code of the client (used as the speech hint). */
  language: string;
  demoMode: boolean;
  kind: "mic" | "file";
  /** Microphone already opened (and allowed) by the start flow. */
  stream?: MediaStream | null;
  file?: File;
  existingSegments?: SegmentItem[];
}

interface QueuedChunk extends PcmChunk {
  id: number;
  attempts: number;
}

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

/* -------------------------------------------------------------------------- */
/* Store                                                                       */
/* -------------------------------------------------------------------------- */

let current: CaptureEngine | null = null;
let snapshot: CaptureSnapshot = IDLE;
const listeners = new Set<() => void>();

function publish(next: CaptureSnapshot) {
  snapshot = next;
  listeners.forEach((l) => l());
  syncUnloadGuard();
}

export function subscribeCapture(cb: () => void) {
  listeners.add(cb);
  return () => {
    listeners.delete(cb);
  };
}
export const getCaptureSnapshot = () => snapshot;
const getServerSnapshot = () => IDLE;

/** The running (or just-finished) capture, for any screen. */
export function useCapture(): CaptureSnapshot {
  return React.useSyncExternalStore(subscribeCapture, getCaptureSnapshot, getServerSnapshot);
}

export function getEngine() {
  return current;
}

export function startCapture(opts: StartOptions): CaptureEngine {
  if (current && isBusyPhase(snapshot.phase)) throw new Error("A consultation is already being recorded.");
  current?.dispose();
  const engine = new CaptureEngine(opts);
  current = engine;
  void engine.start();
  return engine;
}

/** Forget a finished capture (its data now lives on the server). */
export function releaseCapture(consultationId?: string) {
  if (!current) return;
  if (consultationId && snapshot.consultationId !== consultationId) return;
  if (isBusyPhase(snapshot.phase)) return;
  current.dispose();
  current = null;
  publish(IDLE);
}

let unloadBound = false;
function onBeforeUnload(e: BeforeUnloadEvent) {
  if (!isBusyPhase(snapshot.phase)) return;
  e.preventDefault();
  e.returnValue = "";
}
function syncUnloadGuard() {
  if (typeof window === "undefined") return;
  const want = isBusyPhase(snapshot.phase);
  if (want && !unloadBound) {
    window.addEventListener("beforeunload", onBeforeUnload);
    unloadBound = true;
  } else if (!want && unloadBound) {
    window.removeEventListener("beforeunload", onBeforeUnload);
    unloadBound = false;
  }
}

/* -------------------------------------------------------------------------- */
/* Engine                                                                      */
/* -------------------------------------------------------------------------- */

const RETAIN_LIMIT_BYTES = 120 * 1024 * 1024;
const SLOW_ROUTE_AFTER_MS = 12_000;
const MAX_RECONNECTS = 14;

export class CaptureEngine {
  private s: CaptureSnapshot;
  private opts: StartOptions;
  private disposed = false;

  private tap: MicTap | null = null;
  private chunker: Chunker | null = null;
  private wakeLock: { release: () => Promise<void> } | null = null;

  private ws: WebSocket | null = null;
  private wsDownSince = 0;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private reconnectAttempt = 0;
  private closingWs = false;
  private pendingCommands: object[] = [];

  private queue: QueuedChunk[] = [];
  private inflight: QueuedChunk[] = [];
  private failed: QueuedChunk[] = [];
  private retained: QueuedChunk[] = [];
  private retainedBytes = 0;
  private restBusy = false;
  private seq = 0;

  private ticker: ReturnType<typeof setInterval> | null = null;
  private lastTick = 0;
  private activeMs = 0;
  private lastLevelAt = 0;

  private silentMs = 0;
  private quietMs = 0;
  private clipBlocks: number[] = [];
  private voicedMs = 0;
  private alertSetAt = 0;

  private finishing = false;
  private awaitingWsSummary = false;
  private summaryWatchdog: ReturnType<typeof setTimeout> | null = null;

  constructor(opts: StartOptions) {
    this.opts = opts;
    this.s = {
      ...IDLE,
      phase: "preparing",
      caseId: opts.caseId,
      caseTitle: opts.caseTitle,
      consultationId: opts.consultationId,
      sessionType: opts.sessionType,
      kind: opts.kind,
      language: opts.language,
      segments: opts.existingSegments ?? [],
      seconds: opts.existingSegments?.length ? Math.max(0, ...opts.existingSegments.map((x) => x.end_time || 0)) : 0,
    };
    publish(this.s);
  }

  /* ----------------------------- state ----------------------------- */

  private set(patch: Partial<CaptureSnapshot>) {
    if (this.disposed) return;
    this.s = { ...this.s, ...patch };
    publish(this.s);
  }

  private refreshCounts() {
    this.set({
      pending: this.queue.length + this.inflight.length + (this.restBusy ? 1 : 0),
      failedParts: this.failed.length,
    });
  }

  get consultationId() {
    return this.opts.consultationId;
  }

  /* ----------------------------- start ----------------------------- */

  async start() {
    this.lastTick = performance.now();
    this.ticker = setInterval(() => this.tick(), 250);
    void this.requestWakeLock();

    if (this.opts.kind === "file" && this.opts.file) {
      this.set({ phase: "capturing", connection: "open", mic: "none" });
      await this.runFile(this.opts.file);
      return;
    }

    this.connectWs();
    this.chunker = new Chunker(
      (c) => this.enqueue(c),
      (m) => this.onBlock(m),
    );

    try {
      const stream = this.opts.stream ?? (await openMicrophone());
      this.tap = await MicTap.create(stream, (f) => this.onFrame(f));
      this.set({ mic: "on", micProblem: null, phase: "capturing" });
    } catch (err) {
      stopStream(this.opts.stream);
      const reason: MicFailure = err instanceof MicError ? err.reason : "unknown";
      // The session stays open so the advocate can fix the microphone and retry (or run the sample in Demo Mode).
      this.set({ mic: "unavailable", micProblem: reason, phase: "capturing" });
    }
  }

  async retryMicrophone() {
    if (this.tap || this.disposed) return;
    try {
      const stream = await openMicrophone();
      this.tap = await MicTap.create(stream, (f) => this.onFrame(f));
      this.set({ mic: "on", micProblem: null });
    } catch (err) {
      this.set({ mic: "unavailable", micProblem: err instanceof MicError ? err.reason : "unknown" });
    }
  }

  private async requestWakeLock() {
    try {
      const nav = navigator as Navigator & { wakeLock?: { request: (t: "screen") => Promise<{ release: () => Promise<void> }> } };
      if (nav.wakeLock) this.wakeLock = await nav.wakeLock.request("screen");
    } catch {
      // not available: fine
    }
  }

  /* ----------------------------- clock ----------------------------- */

  private tick() {
    const now = performance.now();
    const dt = now - this.lastTick;
    this.lastTick = now;

    if (this.s.phase === "capturing" && this.s.kind === "mic" && !this.s.offRecord) {
      this.activeMs += dt;
      const secs = Math.floor(this.activeMs / 1000);
      if (secs !== this.s.seconds) this.set({ seconds: Math.max(secs, this.s.seconds) });
    }

    // delivered once the socket has handed everything to the network
    if (this.ws && this.ws.readyState === WebSocket.OPEN && this.ws.bufferedAmount === 0 && this.inflight.length) {
      this.inflight = [];
      this.refreshCounts();
    }

    // the connection has been down for a while: deliver parts over the slower route
    if (this.opts.kind === "mic" && !this.finishingTerminal()) {
      const down = !this.ws || this.ws.readyState !== WebSocket.OPEN;
      if (down && this.wsDownSince && now - this.wsDownSince > SLOW_ROUTE_AFTER_MS && this.s.connection !== "slow_route" && this.s.connection !== "offline") {
        this.set({ connection: "slow_route" });
      }
      if (down && (this.s.connection === "slow_route" || this.s.connection === "offline")) this.pump();
    }

    // quality notices that nobody dismissed fade after a while
    if (this.s.alert && this.s.alert.code === "server" && now - this.alertSetAt > 15_000) this.set({ alert: null });
  }

  private finishingTerminal() {
    return this.s.phase === "done" || this.s.phase === "failed";
  }

  /* ---------------------------- audio in ---------------------------- */

  private onFrame(frame: Float32Array) {
    if (this.s.phase !== "capturing" || this.s.offRecord || !this.chunker) return;
    this.chunker.push(frame);
  }

  private onBlock(m: { rms: number; peak: number; clipped: number }) {
    const now = performance.now();
    if (now - this.lastLevelAt > 90) {
      this.lastLevelAt = now;
      this.set({ level: Math.min(1, m.rms * 9) });
    }
    const ms = 100;
    // silence: nothing but room tone for a while
    if (m.rms < 0.002) {
      this.silentMs += ms;
      this.voicedMs = 0;
    } else {
      this.silentMs = 0;
    }
    // too quiet: there is sound, but never at speaking level
    if (m.rms >= 0.002 && m.rms < 0.008) this.quietMs += ms;
    else if (m.rms >= 0.008) this.quietMs = 0;
    // clipping: repeated flat-topped peaks
    this.clipBlocks.push(m.clipped >= 6 ? 1 : 0);
    if (this.clipBlocks.length > 20) this.clipBlocks.shift();
    const clips = this.clipBlocks.reduce((a, b) => a + b, 0);

    if (m.rms >= 0.008) this.voicedMs += ms;

    const cur = this.s.alert;
    if (clips >= 3) return this.raise("clipping");
    if (this.silentMs >= 10_000) return this.raise("silence");
    if (this.quietMs >= 8_000) return this.raise("quiet");
    // conditions cleared: remove our own notice
    if (cur && cur.code !== "server" && this.voicedMs >= 2000 && clips === 0) this.set({ alert: null });
  }

  private raise(code: "silence" | "quiet" | "clipping") {
    if (this.s.alert?.code === code) return;
    this.alertSetAt = performance.now();
    this.set({ alert: { code, message: ALERT_COPY[code], at: this.s.seconds } });
  }

  dismissAlert() {
    this.silentMs = 0;
    this.quietMs = 0;
    this.clipBlocks = [];
    this.set({ alert: null });
  }

  /* ---------------------------- controls ---------------------------- */

  pause() {
    if (this.s.phase !== "capturing" || this.s.kind !== "mic") return;
    this.chunker?.flush();
    this.tap?.setEnabled(false);
    this.set({ phase: "paused", level: 0 });
  }

  resume() {
    if (this.s.phase !== "paused") return;
    if (!this.s.offRecord) this.tap?.setEnabled(true);
    this.lastTick = performance.now();
    this.set({ phase: "capturing" });
  }

  setOffRecord(enabled: boolean) {
    if (this.s.kind !== "mic" || this.s.offRecord === enabled) return;
    if (enabled) {
      // keep what was said just before, then stop capturing
      this.chunker?.flush();
      this.tap?.setEnabled(false);
      this.set({ offRecord: true, level: 0, alert: null });
    } else {
      if (this.s.phase === "capturing") this.tap?.setEnabled(true);
      this.set({ offRecord: false });
    }
    this.sendCommand({ action: "off_the_record", enabled });
  }

  simulate() {
    if (!this.opts.demoMode || this.s.simulating) return false;
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return false;
    this.set({ simulating: true });
    this.sendCommand({ action: "simulate_demo", language: this.opts.language });
    return true;
  }

  private sendCommand(cmd: object) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(cmd));
    else this.pendingCommands.push(cmd);
  }

  /* ----------------------------- socket ----------------------------- */

  private connectWs() {
    if (this.disposed || this.closingWs) return;
    const token = getStoredToken() || "";
    const url = `${getWsBaseUrl()}/ws/consultations/${this.opts.consultationId}?token=${encodeURIComponent(token)}`;
    this.set({ connection: this.reconnectAttempt ? "reconnecting" : "connecting" });
    let ws: WebSocket;
    try {
      ws = new WebSocket(url);
    } catch {
      this.scheduleReconnect();
      return;
    }
    ws.binaryType = "arraybuffer";
    ws.onopen = () => {
      if (this.disposed) return ws.close();
      this.ws = ws;
      this.wsDownSince = 0;
      this.reconnectAttempt = 0;
      this.set({ connection: "open" });
      const cmds = this.pendingCommands.splice(0);
      cmds.forEach((c) => ws.send(JSON.stringify(c)));
      this.pump();
    };
    ws.onmessage = (e) => this.onMessage(e);
    ws.onerror = () => {
      // onclose follows; nothing to do here
    };
    ws.onclose = (e) => this.onSocketClosed(ws, e);
  }

  private onSocketClosed(ws: WebSocket, e: CloseEvent) {
    if (this.ws === ws) this.ws = null;
    if (this.inflight.length) {
      this.queue.unshift(...this.inflight);
      this.inflight = [];
    }
    this.refreshCounts();
    if (this.disposed || this.closingWs) return;

    if (this.awaitingWsSummary) {
      // the connection dropped while the summary was being written
      void this.recoverSummary();
      return;
    }
    if (this.finishingTerminal()) return;

    if ([4001, 4003, 4004, 4009].includes(e.code)) {
      // not allowed: no point retrying the live connection
      this.set({ connection: "offline" });
      if (this.opts.kind === "mic") this.wsDownSince = this.wsDownSince || performance.now();
      return;
    }
    if (!this.wsDownSince) this.wsDownSince = performance.now();
    this.scheduleReconnect();
  }

  private scheduleReconnect() {
    if (this.disposed || this.closingWs || this.reconnectTimer) return;
    if (this.reconnectAttempt >= MAX_RECONNECTS) {
      this.set({ connection: "offline" });
      return;
    }
    const delay = Math.min(8000, 600 * 2 ** this.reconnectAttempt);
    this.reconnectAttempt++;
    if (this.s.connection !== "slow_route") this.set({ connection: "reconnecting" });
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      this.connectWs();
    }, delay);
  }

  private onMessage(e: MessageEvent) {
    if (typeof e.data !== "string") return;
    let msg: Record<string, unknown>;
    try {
      msg = JSON.parse(e.data);
    } catch {
      return;
    }
    switch (msg.type) {
      case "segment": {
        const seg = msg.segment as SegmentItem | undefined;
        if (seg) this.addSegments([seg]);
        const qa = (msg.quality_alert as string | null | undefined) || (seg?.quality_alert ?? null);
        if (qa && !isOffRecordMarker(seg ?? ({ original_text: "" } as SegmentItem))) this.serverAlert(qa);
        break;
      }
      case "quality_alert":
        if (typeof msg.alert === "string") this.serverAlert(msg.alert);
        break;
      case "simulation_complete":
        this.set({ simulating: false });
        break;
      case "processing_complete": {
        const summary = (msg.summary as DraftSummary | undefined) ?? null;
        this.awaitingWsSummary = false;
        this.clearWatchdog();
        this.onSummary(summary);
        break;
      }
      case "error": {
        const code = String(msg.code || "");
        const message = typeof msg.message === "string" ? msg.message : "";
        if (code === "processing_failed") break; // reported by the message just before it
        if (code === "simulation_unavailable") this.set({ simulating: false });
        if (message) this.serverAlert(message);
        break;
      }
      case "processing_failed": {
        const state = String(msg.state || "");
        const message = typeof msg.message === "string" ? msg.message : "";
        this.awaitingWsSummary = false;
        this.clearWatchdog();
        if (state === "empty" || state === "abandoned") this.onSummary(null);
        else if (state === "processing") {
          this.set({ phase: "processing", error: null });
          void this.pollUntilReady(150_000);
        } else {
          this.set({ phase: "failed", error: message || "We couldn't write the summary. The transcript is safe." });
        }
        break;
      }
      default:
        break;
    }
  }

  private serverAlert(message: string) {
    this.alertSetAt = performance.now();
    this.set({ alert: { code: "server", message, at: this.s.seconds } });
  }

  private addSegments(incoming: SegmentItem[], offset = 0) {
    const have = new Set(this.s.segments.map((x) => x.id));
    const fresh = incoming
      .filter((x) => x && x.id && !have.has(x.id))
      .map((x) => (offset && x.start_time < offset - 0.5 ? { ...x, start_time: x.start_time + offset, end_time: x.end_time + offset } : x));
    if (!fresh.length) return;
    const next = [...this.s.segments, ...fresh].sort((a, b) => a.segment_index - b.segment_index);
    this.set({ segments: next });
  }

  /* ----------------------------- delivery ----------------------------- */

  private enqueue(c: PcmChunk) {
    const chunk: QueuedChunk = { ...c, id: ++this.seq, attempts: 0 };
    this.retained.push(chunk);
    this.retainedBytes += c.pcm.byteLength;
    while (this.retainedBytes > RETAIN_LIMIT_BYTES && this.retained.length > 1) {
      const drop = this.retained[0];
      if (this.queue.includes(drop) || this.inflight.includes(drop) || this.failed.includes(drop)) break;
      this.retained.shift();
      this.retainedBytes -= drop.pcm.byteLength;
    }
    this.queue.push(chunk);
    this.refreshCounts();
    this.pump();
  }

  private pump() {
    if (this.disposed) return;
    const ws = this.ws;
    if (this.opts.kind === "mic" && ws && ws.readyState === WebSocket.OPEN) {
      while (this.queue.length && ws.bufferedAmount < 2_000_000) {
        const c = this.queue.shift()!;
        try {
          ws.send(c.pcm.buffer.slice(c.pcm.byteOffset, c.pcm.byteOffset + c.pcm.byteLength));
          this.inflight.push(c);
        } catch {
          this.queue.unshift(c);
          break;
        }
      }
    } else if (this.opts.kind === "file" || this.s.connection === "slow_route" || this.s.connection === "offline") {
      void this.pumpRest();
    }
    this.refreshCounts();
  }

  private async pumpRest() {
    if (this.restBusy || this.disposed) return;
    const c = this.queue.shift();
    if (!c) return;
    this.restBusy = true;
    this.refreshCounts();
    try {
      const form = new FormData();
      form.append("file", encodeWav(c.pcm, TARGET_RATE), `part-${String(c.id).padStart(3, "0")}.wav`);
      form.append("language_hint", this.opts.language);
      form.append("offset_seconds", String(Math.round(c.startSec * 10) / 10));
      const res = await apiFetch<{ segments?: SegmentItem[]; warnings?: string[] }>(`/api/consultations/${this.opts.consultationId}/audio-upload`, {
        method: "POST",
        body: form,
        timeoutMs: 90_000,
      });
      this.addSegments(res?.segments ?? [], c.startSec);
      const warn = res?.warnings?.find(Boolean);
      if (warn) this.serverAlert(warn);
      if (this.s.progress) this.set({ progress: { ...this.s.progress, done: Math.min(this.s.progress.total, this.s.progress.done + 1) } });
    } catch (err) {
      c.attempts++;
      const fatal = err instanceof ApiError && [400, 403, 404, 413, 415].includes(err.status);
      if (c.attempts >= 4 || fatal) {
        this.failed.push(c);
        this.set({ error: errorMessage(err) });
      } else {
        this.queue.unshift(c);
        this.restBusy = false;
        this.refreshCounts();
        await sleep(1200 * c.attempts);
      }
    } finally {
      this.restBusy = false;
      this.refreshCounts();
      if (this.queue.length) void this.pumpRest();
    }
  }

  /** Try the parts that could not be delivered again. */
  retryFailed() {
    if (!this.failed.length) return;
    this.failed.forEach((c) => (c.attempts = 0));
    this.queue.unshift(...this.failed.splice(0));
    this.set({ error: null, phase: this.s.phase === "needs_attention" ? "finishing" : this.s.phase });
    this.refreshCounts();
    this.pump();
    if (this.s.phase === "finishing") void this.finish();
  }

  /** Audio is held on this computer that has not (yet) become text. */
  hasRetainedAudio(): boolean {
    return this.retained.length > 0;
  }

  /** Download everything captured on this computer as a WAV file. */
  saveAudio(): boolean {
    if (!this.retained.length) return false;
    const blob = pcmToWavBlob(this.retained.map((c) => c.pcm));
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `consultation-audio-${new Date().toISOString().slice(0, 16).replace(/[:T]/g, "-")}.wav`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
    return true;
  }

  /* ----------------------------- uploaded file ----------------------------- */

  private async runFile(file: File) {
    try {
      if (file.size > MAX_UPLOAD_BYTES) throw new Error("That file is larger than 250 MB. Split it into shorter recordings and upload them one at a time.");
      this.set({ progress: { done: 0, total: 0 } });
      const samples = await decodeToMono16k(file);
      if (samples.length / TARGET_RATE > MAX_UPLOAD_SECONDS) throw new Error("That recording is longer than 2 hours. Split it into shorter recordings and upload them one at a time.");
      const parts: PcmChunk[] = [];
      const chunker = new Chunker((c) => parts.push(c));
      const step = 16000;
      for (let i = 0; i < samples.length; i += step) chunker.push(samples.subarray(i, Math.min(samples.length, i + step)));
      chunker.flush();
      if (!parts.length) throw new Error("We couldn't hear any speech in that file. Check that it's the right recording.");
      // In Demo Mode the sample transcript does not depend on the audio, so one part is enough.
      const use = this.opts.demoMode ? parts.slice(0, 1) : parts;
      this.set({ progress: { done: 0, total: use.length }, seconds: Math.round(samples.length / TARGET_RATE) });
      use.forEach((c) => {
        const chunk: QueuedChunk = { ...c, id: ++this.seq, attempts: 0 };
        this.queue.push(chunk);
      });
      this.refreshCounts();
      this.pump();
      await this.drain(60 * 60_000);
      if (this.failed.length) {
        this.set({ phase: "needs_attention" });
        return;
      }
      await this.finish();
    } catch (err) {
      this.set({ phase: "failed", error: errorMessage(err, "We couldn't read that audio file. Try a different recording.") });
    }
  }

  /* ----------------------------- finishing ----------------------------- */

  private async drain(timeoutMs: number) {
    const deadline = Date.now() + timeoutMs;
    for (;;) {
      const sending = this.queue.length > 0 || this.restBusy || (this.inflight.length > 0 && !!this.ws);
      if (!sending) return;
      if (Date.now() > deadline) return;
      this.pump();
      await sleep(150);
    }
  }

  /** End the session: send what is left, then ask for the summary. */
  async finish() {
    if (this.disposed) return;
    if (this.finishing && this.s.phase === "finishing") return;
    this.finishing = true;
    this.set({ phase: "finishing", simulating: false, error: null });
    this.chunker?.flush();
    this.tap?.setEnabled(false);
    await this.drain(30_000);
    if (this.queue.length || this.restBusy || this.failed.length) {
      this.finishing = false;
      this.set({ phase: "needs_attention" });
      return;
    }
    this.tap?.stop();
    this.tap = null;
    this.set({ mic: "none", level: 0 });
    await this.requestSummary();
  }

  /** Finish even though some parts could not be delivered. */
  async finishAnyway() {
    this.queue = [];
    this.failed = [];
    this.refreshCounts();
    this.tap?.stop();
    this.tap = null;
    this.set({ mic: "none", level: 0 });
    await this.requestSummary();
  }

  async retrySummary() {
    this.set({ error: null });
    await this.requestSummary(true, true);
  }

  private async requestSummary(forceRest = false, isRetry = false) {
    this.set({ phase: "processing", error: null, level: 0 });
    const ws = this.ws;
    if (!forceRest && this.opts.kind === "mic" && ws && ws.readyState === WebSocket.OPEN) {
      // the live connection also keeps the full recording for full-recording sessions
      this.awaitingWsSummary = true;
      ws.send(JSON.stringify({ action: "stop" }));
      this.summaryWatchdog = setTimeout(() => void this.recoverSummary(), 150_000);
      return;
    }
    await this.restStop(isRetry);
  }

  private clearWatchdog() {
    if (this.summaryWatchdog) clearTimeout(this.summaryWatchdog);
    this.summaryWatchdog = null;
  }

  private async restStop(isRetry = false) {
    const post = (action: "stop" | "retry") =>
      apiFetch<DraftSummary & { status?: string }>(`/api/consultations/${this.opts.consultationId}/${action}`, {
        method: "POST",
        timeoutMs: 170_000,
      });
    try {
      let res: (DraftSummary & { status?: string }) | null;
      try {
        res = await post(isRetry ? "retry" : "stop");
      } catch (err) {
        // "retry" only applies once a session has ended; otherwise end it normally
        if (isRetry && err instanceof ApiError && err.status === 409 && !/cancel/i.test(err.message)) res = await post("stop");
        else throw err;
      }
      if (res && res.brief_id) this.onSummary(res);
      else await this.pollUntilReady(150_000);
    } catch (err) {
      if (err instanceof ApiError && err.status === 400 && /nothing|empty|no transcript/i.test(err.message)) {
        this.onSummary(null);
      } else if (err instanceof ApiError && err.status === 409 && /cancel|nothing/i.test(err.message)) {
        this.onSummary(null);
      } else if (err instanceof ApiError && (err.status === 504 || err.status === 0)) {
        // the request timed out but the server may still be working: check before giving up
        await this.pollUntilReady(60_000);
      } else {
        this.set({ phase: "failed", error: errorMessage(err, "We couldn't write the summary.") });
      }
    }
  }

  /** After the connection dropped or stalled while the summary was being written. */
  private async recoverSummary() {
    if (this.disposed || this.finishingTerminal()) return;
    this.awaitingWsSummary = false;
    this.clearWatchdog();
    try {
      const d = await apiFetch<ConsultationDetail>(`/api/consultations/${this.opts.consultationId}`, { timeoutMs: 15_000 });
      if (d.status === "completed" && d.briefs?.length) return this.onSummary(this.briefToSummary(d));
      if (d.status === "failed") return this.set({ phase: "failed", error: d.processing_error || "We couldn't write the summary. The transcript is safe." });
      if (d.status === "abandoned") return this.onSummary(null);
      if (d.status === "processing") return void (await this.pollUntilReady(150_000));
    } catch {
      // fall through to a fresh request
    }
    await this.restStop();
  }

  private briefToSummary(d: ConsultationDetail): DraftSummary {
    const b = [...d.briefs].sort((x, y) => (y.created_at || "").localeCompare(x.created_at || ""))[0];
    return { brief_id: b.id, consultation_id: d.id, summary: b.summary, summary_status: b.summary_status };
  }

  private async pollUntilReady(maxMs: number) {
    const deadline = Date.now() + maxMs;
    while (Date.now() < deadline && !this.disposed) {
      await sleep(3000);
      try {
        const d = await apiFetch<ConsultationDetail>(`/api/consultations/${this.opts.consultationId}`, { timeoutMs: 15_000 });
        if (d.status === "completed" && d.briefs?.length) return this.onSummary(this.briefToSummary(d));
        if (d.status === "failed") return this.set({ phase: "failed", error: d.processing_error || "We couldn't write the summary. The transcript is safe." });
        if (d.status === "abandoned") return this.onSummary(null);
      } catch {
        // keep trying until the deadline
      }
    }
    if (!this.disposed) this.set({ phase: "failed", error: "Writing the summary is taking longer than expected. The transcript is safe. Try again in a moment." });
  }

  private onSummary(summary: DraftSummary | null) {
    this.finishing = false;
    this.closeConnection();
    this.tap?.stop();
    this.tap = null;
    this.set({
      phase: "done",
      summary: summary && summary.brief_id ? summary : null,
      nothingCaptured: !summary || !summary.brief_id,
      mic: "none",
      level: 0,
      simulating: false,
    });
    this.stopTicker();
    this.retained = [];
    this.retainedBytes = 0;
  }

  /* ----------------------------- teardown ----------------------------- */

  private closeConnection() {
    this.closingWs = true;
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.reconnectTimer = null;
    try {
      this.ws?.close();
    } catch {
      // already closed
    }
    this.ws = null;
  }

  private stopTicker() {
    if (this.ticker) clearInterval(this.ticker);
    this.ticker = null;
    this.wakeLock?.release().catch(() => {});
    this.wakeLock = null;
  }

  dispose() {
    if (this.disposed) return;
    this.disposed = true;
    this.clearWatchdog();
    this.closeConnection();
    this.tap?.stop();
    this.tap = null;
    stopStream(this.opts.stream);
    this.stopTicker();
    this.queue = [];
    this.inflight = [];
    this.retained = [];
  }
}

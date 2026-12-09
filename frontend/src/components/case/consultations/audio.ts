"use client";

/**
 * Browser audio helpers for consultation capture.
 *
 *  openMicrophone()  asks for the microphone with a clear, typed failure reason
 *  MicTap            microphone → 16 kHz mono frames (AudioWorklet, falling back to ScriptProcessor)
 *  Chunker           cuts the stream into speech-sized parts at natural pauses (always under 30 s)
 *  decodeToMono16k   decodes an uploaded audio file to 16 kHz mono
 */

export const TARGET_RATE = 16000;
const BLOCK = 1600; // 100 ms at 16 kHz

/* -------------------------------------------------------------------------- */
/* Microphone access                                                           */
/* -------------------------------------------------------------------------- */

export type MicFailure = "unsupported" | "denied" | "not_found" | "busy" | "insecure" | "unknown";

export class MicError extends Error {
  reason: MicFailure;
  constructor(reason: MicFailure, message: string) {
    super(message);
    this.name = "MicError";
    this.reason = reason;
  }
}

export const MIC_HELP: Record<MicFailure, { title: string; body: string }> = {
  unsupported: {
    title: "This browser can't use the microphone",
    body: "Open CaseSaathi in a recent version of Chrome, Edge, Safari or Firefox to record.",
  },
  insecure: {
    title: "Recording needs a secure connection",
    body: "Open CaseSaathi using its secure (https) address, or on this computer's own address, to use the microphone.",
  },
  denied: {
    title: "Microphone access is blocked",
    body: "Click the lock or camera icon beside the address, allow the microphone for this site, then try again.",
  },
  not_found: {
    title: "No microphone found",
    body: "Connect a microphone or headset, check it is selected in your system sound settings, then try again.",
  },
  busy: {
    title: "The microphone is in use",
    body: "Another app or browser tab is using the microphone. Close it and try again.",
  },
  unknown: {
    title: "The microphone couldn't start",
    body: "Check that it is connected and allowed for this site, then try again.",
  },
};

export async function openMicrophone(): Promise<MediaStream> {
  if (typeof window === "undefined" || !navigator.mediaDevices?.getUserMedia) {
    const insecure = typeof window !== "undefined" && window.isSecureContext === false;
    throw new MicError(insecure ? "insecure" : "unsupported", insecure ? MIC_HELP.insecure.title : MIC_HELP.unsupported.title);
  }
  try {
    return await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
    });
  } catch (err) {
    const name = (err as DOMException)?.name;
    if (name === "NotAllowedError" || name === "SecurityError" || name === "PermissionDeniedError") throw new MicError("denied", MIC_HELP.denied.title);
    if (name === "NotFoundError" || name === "OverconstrainedError" || name === "DevicesNotFoundError") throw new MicError("not_found", MIC_HELP.not_found.title);
    if (name === "NotReadableError" || name === "AbortError" || name === "TrackStartError") throw new MicError("busy", MIC_HELP.busy.title);
    throw new MicError("unknown", MIC_HELP.unknown.title);
  }
}

export function stopStream(stream?: MediaStream | null) {
  stream?.getTracks().forEach((t) => t.stop());
}

/* -------------------------------------------------------------------------- */
/* Resampling                                                                  */
/* -------------------------------------------------------------------------- */

/** Streaming box-filter downsampler (any input rate → 16 kHz). */
export class Resampler {
  private ratio: number;
  private carry = new Float32Array(0);
  private pos = 0;
  constructor(inRate: number, outRate = TARGET_RATE) {
    this.ratio = inRate / outRate;
  }
  push(input: Float32Array): Float32Array {
    if (this.ratio <= 1.0001 && this.ratio >= 0.9999) return input;
    if (this.ratio < 1) return input; // never happens for microphones (≥ 16 kHz)
    const buf = new Float32Array(this.carry.length + input.length);
    buf.set(this.carry);
    buf.set(input, this.carry.length);
    const out: number[] = [];
    let p = this.pos;
    while (p + this.ratio <= buf.length) {
      const end = p + this.ratio;
      let sum = 0;
      let wsum = 0;
      for (let i = Math.floor(p); i < Math.ceil(end); i++) {
        const w = Math.min(i + 1, end) - Math.max(i, p);
        if (w > 0) {
          sum += buf[i] * w;
          wsum += w;
        }
      }
      out.push(wsum ? sum / wsum : 0);
      p += this.ratio;
    }
    const keep = Math.floor(p);
    this.carry = buf.slice(keep);
    this.pos = p - keep;
    return Float32Array.from(out);
  }
}

/* -------------------------------------------------------------------------- */
/* Microphone → frames                                                         */
/* -------------------------------------------------------------------------- */

const WORKLET_SOURCE = `
class CsCapture extends AudioWorkletProcessor {
  constructor() { super(); this.buf = new Float32Array(2048); this.n = 0; }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    for (let i = 0; i < ch.length; i++) {
      this.buf[this.n++] = ch[i];
      if (this.n === 2048) { this.port.postMessage(this.buf.slice(0)); this.n = 0; }
    }
    return true;
  }
}
registerProcessor("cs-capture", CsCapture);
`;

export class MicTap {
  private ctx: AudioContext;
  private source: MediaStreamAudioSourceNode;
  private node: AudioNode;
  private mute: GainNode;
  private resampler: Resampler;
  private stopped = false;
  readonly stream: MediaStream;

  private constructor(stream: MediaStream, ctx: AudioContext, source: MediaStreamAudioSourceNode, node: AudioNode, mute: GainNode, resampler: Resampler) {
    this.stream = stream;
    this.ctx = ctx;
    this.source = source;
    this.node = node;
    this.mute = mute;
    this.resampler = resampler;
  }

  static async create(stream: MediaStream, onFrame: (samples: Float32Array) => void): Promise<MicTap> {
    const Ctor: typeof AudioContext | undefined = window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!Ctor) throw new MicError("unsupported", MIC_HELP.unsupported.title);
    let ctx: AudioContext;
    try {
      ctx = new Ctor({ sampleRate: TARGET_RATE });
    } catch {
      ctx = new Ctor();
    }
    if (ctx.state === "suspended") await ctx.resume().catch(() => {});
    const source = ctx.createMediaStreamSource(stream);
    const mute = ctx.createGain();
    mute.gain.value = 0;
    const resampler = new Resampler(ctx.sampleRate);
    let tap: MicTap | null = null;
    const emit = (frame: Float32Array) => {
      if (tap?.stopped) return;
      const out = resampler.push(frame);
      if (out.length) onFrame(out);
    };

    let node: AudioNode | null = null;
    if (ctx.audioWorklet && typeof AudioWorkletNode !== "undefined") {
      try {
        const url = URL.createObjectURL(new Blob([WORKLET_SOURCE], { type: "application/javascript" }));
        await ctx.audioWorklet.addModule(url);
        URL.revokeObjectURL(url);
        const wn = new AudioWorkletNode(ctx, "cs-capture", { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1] });
        wn.port.onmessage = (e: MessageEvent<Float32Array>) => emit(e.data);
        node = wn;
      } catch {
        node = null;
      }
    }
    if (!node) {
      const sp = ctx.createScriptProcessor(4096, 1, 1);
      sp.onaudioprocess = (e) => emit(new Float32Array(e.inputBuffer.getChannelData(0)));
      node = sp;
    }
    source.connect(node);
    node.connect(mute);
    mute.connect(ctx.destination);
    tap = new MicTap(stream, ctx, source, node, mute, resampler);
    return tap;
  }

  /** Mute or unmute without closing the microphone (used for pause and off the record). */
  setEnabled(on: boolean) {
    this.stream.getAudioTracks().forEach((t) => (t.enabled = on));
  }

  stop() {
    if (this.stopped) return;
    this.stopped = true;
    try {
      this.source.disconnect();
      this.node.disconnect();
      this.mute.disconnect();
    } catch {
      // already disconnected
    }
    stopStream(this.stream);
    if (this.ctx.state !== "closed") this.ctx.close().catch(() => {});
  }
}

/* -------------------------------------------------------------------------- */
/* Chunking at natural pauses                                                  */
/* -------------------------------------------------------------------------- */

export interface PcmChunk {
  pcm: Int16Array;
  /** Seconds of captured audio before this part (pauses not counted). */
  startSec: number;
  durationSec: number;
  rms: number;
}

export interface BlockMetrics {
  rms: number;
  peak: number;
  clipped: number;
}

const VOICE_RMS = 0.008; // about -42 dBFS: ordinary speech is well above this
const MIN_VOICED_BLOCKS = 4; // 0.4 s of speech to be worth sending
const SOFT_CUT_BLOCKS = 60; // cut at a pause after 6 s…
const QUIET_CUT_BLOCKS = 6; // …that lasts 0.6 s
const HARD_CUT_BLOCKS = 180; // never longer than 18 s (the limit is 30 s)

export class Chunker {
  private blocks: Int16Array[] = [];
  private cur = new Int16Array(BLOCK);
  private curLen = 0;
  private trailingQuiet = 0;
  private voiced = 0;
  private sumSq = 0;
  private consumedBlocks = 0; // blocks fully emitted or dropped before the current chunk
  private startBlock = 0;

  constructor(
    private onChunk: (c: PcmChunk) => void,
    private onBlock?: (m: BlockMetrics) => void,
  ) {}

  /** Seconds of audio seen so far. */
  get seconds() {
    return (this.consumedBlocks + this.blocks.length) * (BLOCK / TARGET_RATE);
  }

  push(frame: Float32Array) {
    let i = 0;
    while (i < frame.length) {
      const take = Math.min(BLOCK - this.curLen, frame.length - i);
      for (let k = 0; k < take; k++) {
        const s = Math.max(-1, Math.min(1, frame[i + k]));
        this.cur[this.curLen + k] = s < 0 ? s * 0x8000 : s * 0x7fff;
      }
      this.curLen += take;
      i += take;
      if (this.curLen === BLOCK) {
        this.finishBlock();
        this.cur = new Int16Array(BLOCK);
        this.curLen = 0;
      }
    }
  }

  private finishBlock() {
    let sq = 0;
    let peak = 0;
    let clipped = 0;
    for (let i = 0; i < BLOCK; i++) {
      const v = Math.abs(this.cur[i]);
      sq += v * v;
      if (v > peak) peak = v;
      if (v >= 32440) clipped++;
    }
    const rms = Math.sqrt(sq / BLOCK) / 32768;
    this.onBlock?.({ rms, peak: peak / 32768, clipped });
    this.blocks.push(this.cur);
    this.sumSq += rms * rms;
    if (rms >= VOICE_RMS) {
      this.voiced++;
      this.trailingQuiet = 0;
    } else {
      this.trailingQuiet++;
    }
    const n = this.blocks.length;
    if (n >= HARD_CUT_BLOCKS || (n >= SOFT_CUT_BLOCKS && this.trailingQuiet >= QUIET_CUT_BLOCKS)) this.emit();
  }

  private emit() {
    const n = this.blocks.length;
    if (!n) return;
    const send = this.voiced >= MIN_VOICED_BLOCKS;
    if (send) {
      const pcm = new Int16Array(n * BLOCK);
      this.blocks.forEach((b, idx) => pcm.set(b, idx * BLOCK));
      this.onChunk({
        pcm,
        startSec: this.startBlock * (BLOCK / TARGET_RATE),
        durationSec: n * (BLOCK / TARGET_RATE),
        rms: Math.sqrt(this.sumSq / n),
      });
    }
    this.consumedBlocks += n;
    this.startBlock = this.consumedBlocks;
    this.blocks = [];
    this.trailingQuiet = 0;
    this.voiced = 0;
    this.sumSq = 0;
  }

  /** Send whatever is buffered (pause, off the record, stop). */
  flush() {
    if (this.curLen > 0) {
      // pad the partial block with silence so nothing is lost
      this.cur.fill(0, this.curLen);
      this.finishBlock();
      this.cur = new Int16Array(BLOCK);
      this.curLen = 0;
    }
    this.emit();
  }
}

/* -------------------------------------------------------------------------- */
/* Uploaded files                                                              */
/* -------------------------------------------------------------------------- */

export const MAX_UPLOAD_BYTES = 250 * 1024 * 1024;
export const MAX_UPLOAD_SECONDS = 2 * 60 * 60;

/** Decode any audio file the browser understands to 16 kHz mono samples. */
export async function decodeToMono16k(file: File): Promise<Float32Array> {
  const Ctor: typeof AudioContext | undefined = window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!Ctor) throw new MicError("unsupported", MIC_HELP.unsupported.title);
  let ctx: AudioContext;
  try {
    ctx = new Ctor({ sampleRate: TARGET_RATE });
  } catch {
    ctx = new Ctor();
  }
  try {
    const data = await file.arrayBuffer();
    const audio = await ctx.decodeAudioData(data);
    const mono = new Float32Array(audio.length);
    for (let ch = 0; ch < audio.numberOfChannels; ch++) {
      const c = audio.getChannelData(ch);
      for (let i = 0; i < c.length; i++) mono[i] += c[i] / audio.numberOfChannels;
    }
    return new Resampler(audio.sampleRate).push(mono);
  } finally {
    if (ctx.state !== "closed") ctx.close().catch(() => {});
  }
}

export function pcmToWavBlob(chunks: Int16Array[]): Blob {
  const total = chunks.reduce((n, c) => n + c.length, 0);
  const buffer = new ArrayBuffer(44 + total * 2);
  const view = new DataView(buffer);
  const str = (o: number, s: string) => {
    for (let i = 0; i < s.length; i++) view.setUint8(o + i, s.charCodeAt(i));
  };
  str(0, "RIFF");
  view.setUint32(4, 36 + total * 2, true);
  str(8, "WAVE");
  str(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, TARGET_RATE, true);
  view.setUint32(28, TARGET_RATE * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  str(36, "data");
  view.setUint32(40, total * 2, true);
  let off = 44;
  for (const c of chunks) {
    for (let i = 0; i < c.length; i++, off += 2) view.setInt16(off, c[i], true);
  }
  return new Blob([buffer], { type: "audio/wav" });
}

"use client";

import React, { useEffect, useRef, useState } from "react";
import { Loader2, Mic, Square } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { getApiBaseUrl, getStoredToken } from "@/lib/api";

interface VoiceDictateButtonProps {
  onTranscript: (text: string) => void;
  languageHint?: string;
  contextHint?: "qa" | "fact" | "hearing" | "task" | "summary";
  label?: string;
  compact?: boolean;
  disabled?: boolean;
  className?: string;
}

function encodePcm16ToWavBlob(samples: number[], sampleRate = 16000): Blob {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);

  const writeStr = (offset: number, s: string) => {
    for (let i = 0; i < s.length; i++) {
      view.setUint8(offset + i, s.charCodeAt(i));
    }
  };

  writeStr(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // Mono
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

export default function VoiceDictateButton({
  onTranscript,
  languageHint,
  contextHint,
  label = "Dictate",
  compact = false,
  disabled = false,
  className = "",
}: VoiceDictateButtonProps) {
  const { systemStatus } = useAuth();
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [statusNote, setStatusNote] = useState<string | null>(null);

  const audioCtxRef = useRef<AudioContext | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const processorRef = useRef<ScriptProcessorNode | null>(null);
  const samplesRef = useRef<number[]>([]);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const cleanupHardware = () => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    processorRef.current?.disconnect();
    processorRef.current = null;
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    if (audioCtxRef.current && audioCtxRef.current.state !== "closed") {
      audioCtxRef.current.close().catch(() => {});
    }
    audioCtxRef.current = null;
  };

  useEffect(() => {
    return () => {
      cleanupHardware();
    };
  }, []);

  const uploadAudioBlob = async (blob: Blob) => {
    setTranscribing(true);
    setStatusNote(null);
    try {
      const form = new FormData();
      form.append("file", blob, "dictation.wav");
      if (languageHint) form.append("language_hint", languageHint);
      if (contextHint) form.append("context_hint", contextHint);

      const token = getStoredToken();
      const res = await fetch(`${getApiBaseUrl()}/api/speech/transcribe`, {
        method: "POST",
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        body: form,
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `STT failed (${res.status})`);
      }
      const data = (await res.json()) as {
        text?: string;
        warning?: string | null;
      };
      const text = (data.text || "").trim();
      if (text) {
        onTranscript(text);
      } else {
        setStatusNote(
          data.warning || "No clear speech caught — try speaking closer to mic."
        );
      }
    } catch (err) {
      setStatusNote(err instanceof Error ? err.message : "Voice capture failed");
    } finally {
      setTranscribing(false);
    }
  };

  const handleToggle = async () => {
    if (transcribing || disabled) return;

    if (!recording) {
      setStatusNote(null);
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        streamRef.current = stream;

        const ctx = new AudioContext({ sampleRate: 16000 });
        if (ctx.state === "suspended") {
          await ctx.resume();
        }
        audioCtxRef.current = ctx;

        const source = ctx.createMediaStreamSource(stream);
        const processor = ctx.createScriptProcessor(4096, 1, 1);
        const silentGain = ctx.createGain();
        silentGain.gain.value = 0;
        processorRef.current = processor;

        samplesRef.current = [];
        processor.onaudioprocess = (e) => {
          const input = e.inputBuffer.getChannelData(0);
          const buf = samplesRef.current;
          for (let i = 0; i < input.length; i++) {
            const clamped = Math.max(-1, Math.min(1, input[i]));
            buf.push(clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff);
          }
        };

        source.connect(processor);
        processor.connect(silentGain);
        silentGain.connect(ctx.destination);

        setSeconds(0);
        timerRef.current = setInterval(() => {
          setSeconds((s) => s + 1);
        }, 1000);
        setRecording(true);
      } catch {
        if (systemStatus?.demo_mode) {
          const demoSamples = new Array<number>(8000).fill(0);
          await uploadAudioBlob(encodePcm16ToWavBlob(demoSamples, 16000));
        } else {
          setStatusNote("Microphone unavailable or permission denied.");
        }
      }
    } else {
      setRecording(false);
      cleanupHardware();
      const captured = samplesRef.current.splice(0);
      if (captured.length < 4000) {
        if (systemStatus?.demo_mode) {
          await uploadAudioBlob(
            encodePcm16ToWavBlob(new Array<number>(8000).fill(0), 16000)
          );
        } else {
          setStatusNote("Recording too short — hold/speak for at least 1 second.");
        }
        return;
      }
      await uploadAudioBlob(encodePcm16ToWavBlob(captured, 16000));
    }
  };

  return (
    <div className={`inline-flex flex-col items-start gap-1 ${className}`}>
      <button
        type="button"
        disabled={disabled || transcribing}
        onClick={handleToggle}
        title={
          recording
            ? "Click to stop and transcribe via Sarvam AI / Gemini"
            : "Click to dictate by voice (Sarvam AI + Gemini failover)"
        }
        className={`inline-flex items-center gap-1.5 rounded-xl font-bold transition disabled:opacity-50 ${
          compact ? "min-h-[38px] px-3 py-1.5 text-xs" : "min-h-[44px] px-3.5 py-2 text-xs"
        } ${
          recording
            ? "animate-pulse bg-red-600 text-white shadow hover:bg-red-700"
            : "border border-amber-400 bg-amber-50 text-amber-950 hover:bg-amber-100"
        }`}
      >
        {transcribing ? (
          <>
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            <span>Transcribing...</span>
          </>
        ) : recording ? (
          <>
            <Square className="h-3 w-3 fill-current" />
            <span>Stop ({seconds}s)</span>
          </>
        ) : (
          <>
            <Mic className="h-3.5 w-3.5 text-amber-700" />
            <span>{label}</span>
          </>
        )}
      </button>
      {statusNote && (
        <span className="text-[11px] font-medium text-amber-800">{statusNote}</span>
      )}
    </div>
  );
}

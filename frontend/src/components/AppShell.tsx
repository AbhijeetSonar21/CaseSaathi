"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  FileClock,
  FolderKanban,
  Loader2,
  LogOut,
  Mic,
  Scale,
  Send,
  ShieldAlert,
  Sparkles,
  Square,
} from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { apiFetch, getApiBaseUrl, getStoredToken } from "@/lib/api";
import { VoiceCommandPreview } from "@/lib/types";
import VoiceCommandModal from "@/components/VoiceCommandModal";

interface AppShellProps {
  children: React.ReactNode;
  onTaskCreatedFromVoice?: (caseId: string) => void;
}

function encodeWavFromSamples(samples: number[], sampleRate = 16000): Blob {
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
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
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

export default function AppShell({
  children,
  onTaskCreatedFromVoice,
}: AppShellProps) {
  const { user, systemStatus, logout } = useAuth();
  const pathname = usePathname();
  const router = useRouter();

  const [commandText, setCommandText] = useState("");
  const [parsing, setParsing] = useState(false);
  const [listening, setListening] = useState(false);
  const [transcribingMic, setTranscribingMic] = useState(false);
  const [commandPreview, setCommandPreview] = useState<VoiceCommandPreview | null>(null);
  const [voiceError, setVoiceError] = useState<string | null>(null);

  const audioCtxRef = useRef<AudioContext | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const processorRef = useRef<ScriptProcessorNode | null>(null);
  const samplesRef = useRef<number[]>([]);

  const cleanupMic = () => {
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
      cleanupMic();
    };
  }, []);

  const handleParseCommand = async (textOverride?: string) => {
    const query = (textOverride ?? commandText).trim();
    if (!query || parsing) return;
    setParsing(true);
    setVoiceError(null);
    try {
      const preview = await apiFetch<VoiceCommandPreview>("/api/cases/voice-command", {
        method: "POST",
        body: JSON.stringify({ command_text: query }),
      });
      setCommandPreview(preview);
    } catch (err) {
      setVoiceError(err instanceof Error ? err.message : "Could not parse voice command");
    } finally {
      setParsing(false);
    }
  };

  const transcribeCommandBlob = async (blob: Blob) => {
    setTranscribingMic(true);
    setVoiceError(null);
    try {
      const form = new FormData();
      form.append("file", blob, "voice_command.wav");
      form.append("context_hint", "task");
      const token = getStoredToken();
      const res = await fetch(`${getApiBaseUrl()}/api/speech/transcribe`, {
        method: "POST",
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        body: form,
      });
      if (!res.ok) {
        throw new Error(`Speech transcription failed (${res.status})`);
      }
      const data = (await res.json()) as { text?: string; warning?: string | null };
      const text = (data.text || "").trim();
      if (!text) {
        setVoiceError(data.warning || "No clear speech caught — please speak again.");
        return;
      }
      setCommandText(text);
      await handleParseCommand(text);
    } catch (err) {
      setVoiceError(err instanceof Error ? err.message : "Voice capture failed");
    } finally {
      setTranscribingMic(false);
    }
  };

  const handleBrowserMicVoiceCommand = async () => {
    if (transcribingMic || parsing) return;
    if (!listening) {
      setVoiceError(null);
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        streamRef.current = stream;
        const ctx = new AudioContext({ sampleRate: 16000 });
        if (ctx.state === "suspended") await ctx.resume();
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
        setListening(true);
      } catch {
        if (systemStatus?.demo_mode) {
          const sample =
            "Remind me to collect the 7/12 extract for the Patil case by Friday";
          setCommandText(sample);
          await handleParseCommand(sample);
        } else {
          setVoiceError("Microphone unavailable or permission denied.");
        }
      }
    } else {
      setListening(false);
      cleanupMic();
      const captured = samplesRef.current.splice(0);
      if (captured.length < 4000) {
        if (systemStatus?.demo_mode) {
          await transcribeCommandBlob(
            encodeWavFromSamples(new Array<number>(8000).fill(0), 16000)
          );
        } else {
          setVoiceError("Recording too short — speak your full command before stopping.");
        }
        return;
      }
      await transcribeCommandBlob(encodeWavFromSamples(captured, 16000));
    }
  };

  const roleLabels: Record<string, string> = {
    senior_advocate: "Senior Advocate",
    junior_advocate: "Junior Advocate",
    paralegal: "Paralegal",
  };

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="sticky top-0 z-40 border-b border-slate-800 bg-navy-900 text-white shadow-md">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          {/* Brand + Demo Mode Pill */}
          <div className="flex items-center gap-3">
            <Link
              href="/"
              className="flex items-center gap-2.5 rounded-xl px-1 py-1 hover:bg-navy-800"
            >
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-amber-500 text-navy-950 shadow">
                <Scale className="h-5 w-5" />
              </div>
              <div>
                <div className="text-lg font-bold leading-tight tracking-tight">
                  CaseSaathi
                </div>
                <div className="text-[11px] font-medium text-slate-300">
                  Voice-First Legal Workspace
                </div>
              </div>
            </Link>

            {systemStatus?.demo_mode ? (
              <span
                title="Running deterministic MockSpeechProvider & MockLLMProvider"
                className="inline-flex items-center gap-1.5 rounded-full border border-amber-400/50 bg-amber-500/20 px-3 py-1 text-xs font-semibold text-amber-200"
              >
                <ShieldAlert className="h-3.5 w-3.5 text-amber-300" />
                Demo Mode — Live API keys not set
              </span>
            ) : systemStatus ? (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/40 bg-emerald-500/20 px-3 py-1 text-xs font-semibold text-emerald-200">
                <Sparkles className="h-3.5 w-3.5" />
                Live AI Active ({systemStatus.speech_provider}/{systemStatus.llm_provider})
              </span>
            ) : null}
          </div>

          {/* Global Voice Command Bar */}
          {user && (
            <div className="order-3 w-full lg:order-2 lg:max-w-xl lg:flex-1">
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  handleParseCommand();
                }}
                className="flex items-center gap-2 rounded-xl border border-slate-700 bg-navy-800 px-2.5 py-1.5"
              >
                <button
                  type="button"
                  disabled={transcribingMic || parsing}
                  onClick={handleBrowserMicVoiceCommand}
                  title={
                    listening
                      ? "Click to stop recording and transcribe via Sarvam AI / Gemini"
                      : "Click to record voice command, then click Stop"
                  }
                  className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg transition disabled:opacity-50 ${
                    listening
                      ? "animate-pulse bg-red-500 text-white"
                      : "bg-amber-500 text-navy-950 hover:bg-amber-400"
                  }`}
                >
                  {transcribingMic ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : listening ? (
                    <Square className="h-3.5 w-3.5 fill-current" />
                  ) : (
                    <Mic className="h-4 w-4" />
                  )}
                </button>
                <input
                  type="text"
                  value={commandText}
                  onChange={(e) => setCommandText(e.target.value)}
                  placeholder={
                    listening
                      ? "Recording voice command... click red Stop when finished"
                      : transcribingMic
                      ? "Transcribing voice command..."
                      : 'Voice command: e.g. "Remind me to collect 7/12 extract for Patil by Friday"'
                  }
                  className="w-full bg-transparent text-sm text-white placeholder-slate-400 focus:outline-none"
                />
                <button
                  type="button"
                  onClick={() => {
                    const sample =
                      "Remind me to collect the 7/12 extract for the Patil case by Friday";
                    setCommandText(sample);
                    handleParseCommand(sample);
                  }}
                  className="hidden shrink-0 rounded-lg border border-slate-600 px-2 py-1 text-[11px] font-medium text-slate-300 hover:bg-slate-700 sm:inline-block"
                >
                  Sample
                </button>
                <button
                  type="submit"
                  disabled={parsing || transcribingMic || !commandText.trim()}
                  className="flex h-9 shrink-0 items-center gap-1 rounded-lg bg-slate-700 px-3 text-xs font-semibold text-white hover:bg-slate-600 disabled:opacity-40"
                >
                  <Send className="h-3.5 w-3.5" />
                  {parsing ? "..." : "Run"}
                </button>
              </form>
              {voiceError && (
                <p className="mt-1 text-xs text-red-300">{voiceError}</p>
              )}
            </div>
          )}

          {/* Nav + User Info */}
          {user && (
            <div className="order-2 flex items-center gap-2 lg:order-3">
              <Link
                href="/"
                className={`flex min-h-[40px] items-center gap-1.5 rounded-xl px-3 py-1.5 text-sm font-semibold ${
                  pathname === "/"
                    ? "bg-slate-700 text-white"
                    : "text-slate-300 hover:bg-navy-800 hover:text-white"
                }`}
              >
                <FolderKanban className="h-4 w-4" />
                <span className="hidden sm:inline">Cases</span>
              </Link>
              <Link
                href="/audit"
                className={`flex min-h-[40px] items-center gap-1.5 rounded-xl px-3 py-1.5 text-sm font-semibold ${
                  pathname === "/audit"
                    ? "bg-slate-700 text-white"
                    : "text-slate-300 hover:bg-navy-800 hover:text-white"
                }`}
              >
                <FileClock className="h-4 w-4" />
                <span className="hidden sm:inline">Audit</span>
              </Link>

              <div className="hidden border-l border-slate-700 pl-3 text-right md:block">
                <div className="text-xs font-semibold text-white">
                  {user.full_name}
                </div>
                <div className="text-[11px] text-amber-300">
                  {roleLabels[user.role] || user.role}
                </div>
              </div>

              <button
                onClick={() => {
                  logout();
                  router.push("/login");
                }}
                className="flex min-h-[40px] items-center gap-1.5 rounded-xl border border-slate-700 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-800"
                title="Sign out"
              >
                <LogOut className="h-4 w-4" />
                <span className="hidden sm:inline">Logout</span>
              </button>
            </div>
          )}
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6">{children}</main>

      {commandPreview && (
        <VoiceCommandModal
          preview={commandPreview}
          onClose={() => setCommandPreview(null)}
          onSaved={(caseId) => {
            setCommandPreview(null);
            setCommandText("");
            if (onTaskCreatedFromVoice) {
              onTaskCreatedFromVoice(caseId);
            } else {
              router.push(`/cases/${caseId}?tab=tasks`);
            }
          }}
        />
      )}
    </div>
  );
}

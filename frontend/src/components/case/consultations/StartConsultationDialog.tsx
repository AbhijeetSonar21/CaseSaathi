"use client";

import * as React from "react";
import { AudioLines, Captions, FileAudio, Mic, PenLine, ShieldCheck, Upload } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { apiFetch, errorMessage } from "@/lib/api";
import { useApi } from "@/lib/data";
import { languageLabel, languageName, languageTag, normalizeLanguage, useLanguages } from "@/lib/languages";
import { cn, formatBytes } from "@/lib/utils";
import {
  Button,
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  Field,
  Notice,
  RadioCards,
  Select,
  toast,
} from "@/components/ui";
import { useCase } from "../CaseContext";
import { LevelMeter } from "@/components/voice";
import { MAX_UPLOAD_BYTES, MIC_HELP, MicError, openMicrophone, stopStream, type MicFailure } from "./audio";
import { startCapture } from "./capture";
import { FALLBACK_CONSENT, MODE_DETAIL, MODE_LABEL, type ConsentCopy, type ConsultationRow, type SessionType } from "./meta";

type Mode = SessionType | "upload";
type Step = "setup" | "consent" | "declined";

const PREF_KEY = "casesaathi.consultation.mode";

function readPref(): Mode {
  try {
    const v = localStorage.getItem(PREF_KEY);
    if (v === "full_recording" || v === "live_no_audio" || v === "dictation" || v === "upload") return v;
  } catch {
    // storage unavailable
  }
  return "full_recording";
}

/** Live level of an open microphone, for the "is it working" check. */
function useStreamLevel(stream: MediaStream | null) {
  const [level, setLevel] = React.useState(0);
  React.useEffect(() => {
    if (!stream) return;
    let raf = 0;
    let ctx: AudioContext | null = null;
    try {
      ctx = new AudioContext();
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 512;
      ctx.createMediaStreamSource(stream).connect(analyser);
      const data = new Float32Array(analyser.fftSize);
      const loop = () => {
        analyser.getFloatTimeDomainData(data);
        let sq = 0;
        for (let i = 0; i < data.length; i++) sq += data[i] * data[i];
        setLevel((p) => p * 0.6 + Math.min(1, Math.sqrt(sq / data.length) * 9) * 0.4);
        raf = requestAnimationFrame(loop);
      };
      loop();
    } catch {
      // meter is optional
    }
    return () => {
      cancelAnimationFrame(raf);
      ctx?.close().catch(() => {});
      setLevel(0);
    };
  }, [stream]);
  return level;
}

export function StartConsultationDialog({
  open,
  onOpenChange,
  onStarted,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onStarted: (consultationId: string) => void;
}) {
  const { caseId, data, api, refresh } = useCase();
  const { systemStatus } = useAuth();
  const demo = !!systemStatus?.demo_mode;
  const languages = useLanguages();
  const { data: copy } = useApi<ConsentCopy>("/api/consultations/consent-copy");
  const consentTexts = React.useMemo<ConsentCopy>(() => (copy && copy.en ? copy : FALLBACK_CONSENT), [copy]);

  const caseLang = normalizeLanguage(data?.client?.language || data?.language || "en");
  const [step, setStep] = React.useState<Step>("setup");
  const [language, setLanguage] = React.useState(caseLang);
  const [consentLang, setConsentLang] = React.useState(caseLang);
  const [mode, setMode] = React.useState<Mode>("full_recording");
  const [file, setFile] = React.useState<File | null>(null);
  const [stream, setStream] = React.useState<MediaStream | null>(null);
  const [micProblem, setMicProblem] = React.useState<MicFailure | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const handedOff = React.useRef(false);
  const fileInput = React.useRef<HTMLInputElement>(null);
  const level = useStreamLevel(step === "consent" ? stream : null);

  // Fresh state every time the dialog opens.
  React.useEffect(() => {
    if (!open) return;
    handedOff.current = false;
    setStep("setup");
    setLanguage(caseLang);
    setConsentLang(caseLang);
    setMode(readPref());
    setFile(null);
    setMicProblem(null);
    setError(null);
    setBusy(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  // Release the microphone if the dialog closes without starting.
  React.useEffect(() => {
    if (open) return;
    if (stream && !handedOff.current) stopStream(stream);
    setStream(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const needsMic = mode !== "upload";
  const needsConsent = mode !== "dictation";
  const speechLanguages = languages.filter((l) => l.supports_speech);

  const modeOptions = [
    { value: "full_recording" as const, title: MODE_LABEL.full_recording, description: MODE_DETAIL.full_recording, icon: <Mic /> },
    { value: "live_no_audio" as const, title: MODE_LABEL.live_no_audio, description: MODE_DETAIL.live_no_audio, icon: <Captions /> },
    { value: "dictation" as const, title: "Dictate notes", description: MODE_DETAIL.dictation, icon: <PenLine /> },
    {
      value: "upload" as const,
      title: "Upload a recording",
      description: "Transcribe an audio file you already have. The audio itself is not kept.",
      icon: <Upload />,
    },
  ];

  /** Ask for the microphone. Returns the stream, or null when it can't be used. */
  const acquireMic = async (): Promise<MediaStream | null> => {
    setMicProblem(null);
    stopStream(stream);
    setStream(null);
    try {
      const s = await openMicrophone();
      setStream(s);
      return s;
    } catch (err) {
      setMicProblem(err instanceof MicError ? err.reason : "unknown");
      return null;
    }
  };

  const onContinue = async () => {
    setError(null);
    try {
      localStorage.setItem(PREF_KEY, mode);
    } catch {
      // ignore
    }
    if (mode === "upload" && !file) {
      setError("Choose the audio file to transcribe.");
      return;
    }
    let s: MediaStream | null = null;
    if (needsMic) {
      setBusy(true);
      s = await acquireMic();
      setBusy(false);
      // Without a microphone the sample consultation is still available in Demo Mode.
      if (!s && !demo) return;
    }
    if (needsConsent) {
      setStep("consent");
      return;
    }
    await startSession("dictation", s);
  };

  const startSession = async (sessionType: SessionType, mic: MediaStream | null) => {
    setBusy(true);
    setError(null);
    const consented = sessionType !== "dictation";
    try {
      const created = await apiFetch<ConsultationRow>(api.consultations, {
        method: "POST",
        body: JSON.stringify({ session_type: sessionType, consent_language: consented ? consentLang : language }),
      });
      if (consented) {
        await apiFetch(`/api/consultations/${created.id}/consent`, {
          method: "POST",
          body: JSON.stringify({ consent_status: "granted", consent_language: consentLang }),
        });
      }
      handedOff.current = true;
      const fromFile = mode === "upload" && sessionType !== "dictation";
      startCapture({
        caseId,
        caseTitle: data?.title || "",
        consultationId: created.id,
        sessionType,
        language,
        demoMode: demo,
        kind: fromFile ? "file" : "mic",
        stream: fromFile ? null : mic,
        file: fromFile && file ? file : undefined,
      });
      setStream(null);
      toast.success(fromFile ? "Transcribing the recording" : sessionType === "dictation" ? "Dictation started" : "Recording started");
      void refresh();
      onStarted(created.id);
      onOpenChange(false);
    } catch (err) {
      setError(errorMessage(err, "We couldn't start the session."));
    } finally {
      setBusy(false);
    }
  };

  const decline = async () => {
    setBusy(true);
    setError(null);
    try {
      const sessionType: SessionType = mode === "upload" ? "live_no_audio" : (mode as SessionType);
      const created = await apiFetch<ConsultationRow>(api.consultations, {
        method: "POST",
        body: JSON.stringify({ session_type: sessionType, consent_language: consentLang }),
      });
      await apiFetch(`/api/consultations/${created.id}/consent`, {
        method: "POST",
        body: JSON.stringify({ consent_status: "declined", consent_language: consentLang }),
      });
      stopStream(stream);
      setStream(null);
      setStep("declined");
      toast.message("Client declined", { description: "Nothing was recorded. The decision is saved in the case record." });
      void refresh();
    } catch (err) {
      setError(errorMessage(err, "We couldn't save the client's decision."));
    } finally {
      setBusy(false);
    }
  };

  const dictateInstead = async () => {
    setMode("dictation");
    setBusy(true);
    const s = await acquireMic();
    setBusy(false);
    if (!s && !demo) {
      setStep("setup");
      return;
    }
    await startSession("dictation", s);
  };

  /* ------------------------------ consent text ------------------------------ */

  const localText = consentTexts[consentLang];
  const englishText = consentTexts.en ?? FALLBACK_CONSENT.en;
  const hasLocal = consentLang !== "en" && !!localText;
  const missingLocal = consentLang !== "en" && !localText;

  return (
    <Dialog open={open} onOpenChange={(o) => !busy && onOpenChange(o)}>
      <DialogContent size="lg">
        {step === "setup" && (
          <>
            <DialogHeader
              icon={<Mic />}
              title="Record a consultation"
              description="Choose how to capture it. You will review the summary before anything enters the case file."
            />
            <DialogBody className="space-y-5">
              <Field label="Client's language" htmlFor="consult-language" hint="Used to understand the conversation and to word the consent.">
                <Select
                  id="consult-language"
                  value={language}
                  onValueChange={(v) => {
                    setLanguage(v);
                    setConsentLang(v);
                  }}
                  options={speechLanguages.map((l) => ({
                    value: l.code,
                    label: l.code === "en" ? "English" : `${l.native} · ${l.name}`,
                  }))}
                />
              </Field>

              <Field label="How do you want to capture it?">
                <RadioCards value={mode} onValueChange={(v) => setMode(v)} options={modeOptions} columns={2} />
              </Field>

              {mode === "upload" && (
                <div className="rounded-xl border border-dashed border-border-strong bg-surface-muted/60 p-4">
                  <input
                    ref={fileInput}
                    type="file"
                    accept="audio/*,.mp3,.m4a,.wav,.ogg,.opus,.webm,.aac,.flac"
                    className="sr-only"
                    aria-label="Audio file"
                    onChange={(e) => {
                      const f = e.target.files?.[0] ?? null;
                      if (f && f.size > MAX_UPLOAD_BYTES) {
                        setError("That file is larger than 250 MB. Split it into shorter recordings.");
                        setFile(null);
                      } else {
                        setError(null);
                        setFile(f);
                      }
                    }}
                  />
                  <div className="flex flex-wrap items-center gap-3">
                    <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-surface text-fg-muted shadow-xs">
                      <FileAudio className="size-4" />
                    </span>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-medium text-fg">{file ? file.name : "No file chosen"}</p>
                      <p className="text-xs text-fg-subtle">{file ? formatBytes(file.size) : "MP3, M4A, WAV, OGG, WebM or FLAC, up to 250 MB"}</p>
                    </div>
                    <Button variant="secondary" size="sm" onClick={() => fileInput.current?.click()}>
                      {file ? "Choose another" : "Choose file"}
                    </Button>
                  </div>
                </div>
              )}

              {micProblem && needsMic && (
                <Notice
                  tone={demo ? "warning" : "danger"}
                  title={MIC_HELP[micProblem].title}
                  action={
                    <Button variant="secondary" size="xs" onClick={() => void onContinue()} loading={busy}>
                      Try again
                    </Button>
                  }
                >
                  {MIC_HELP[micProblem].body}
                </Notice>
              )}

              {error && (
                <Notice tone="danger" title="Couldn't continue">
                  {error}
                </Notice>
              )}
            </DialogBody>
            <DialogFooter>
              <Button variant="ghost" onClick={() => onOpenChange(false)} disabled={busy}>
                Cancel
              </Button>
              <Button variant="primary" onClick={() => void onContinue()} loading={busy}>
                {needsConsent ? "Continue to consent" : mode === "dictation" ? "Start dictating" : "Continue"}
              </Button>
            </DialogFooter>
          </>
        )}

        {step === "consent" && (
          <>
            <DialogHeader
              icon={<ShieldCheck />}
              title="Ask for the client's consent"
              description={`Read this to the client in ${languageName(consentLang)}. Recording starts only after they agree.`}
            />
            <DialogBody className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-sm font-medium text-fg">Wording</span>
                <Select
                  size="sm"
                  className="w-52"
                  aria-label="Language of the consent wording"
                  value={consentLang}
                  onValueChange={setConsentLang}
                  options={speechLanguages.map((l) => ({ value: l.code, label: languageLabel(l.code) }))}
                />
              </div>

              <div className="rounded-xl border border-border bg-surface-muted/70 p-5">
                {hasLocal ? (
                  <div lang={languageTag(consentLang)}>
                    <p className="text-md font-semibold text-fg">{localText.title}</p>
                    <p className="mt-2 text-md leading-8 text-fg">{localText.body}</p>
                  </div>
                ) : (
                  <div lang="en-IN">
                    <p className="text-md font-semibold text-fg">{englishText.title}</p>
                    <p className="mt-2 text-md leading-8 text-fg">{englishText.body}</p>
                  </div>
                )}
                {hasLocal && (
                  <div className="mt-4 border-t border-border pt-3" lang="en-IN">
                    <p className="eyebrow">In English</p>
                    <p className="mt-1 text-sm leading-relaxed text-fg-muted">{englishText.body}</p>
                  </div>
                )}
              </div>
              {missingLocal && (
                <p className="text-xs text-fg-subtle">
                  The written wording isn't available in {languageName(consentLang)} yet. Read the English text and explain it to the client in their language.
                </p>
              )}

              {needsMic && (
                <div className="flex items-center gap-3 rounded-lg border border-border bg-surface px-3.5 py-2.5">
                  <span className={cn("flex size-7 items-center justify-center rounded-full", stream ? "bg-success-soft text-success" : "bg-surface-sunken text-fg-subtle")}>
                    <AudioLines className="size-4" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium text-fg">{stream ? "Microphone ready" : "No microphone connected"}</p>
                    <p className="text-xs text-fg-subtle">{stream ? "Say a few words to check the level." : demo ? "You can still run the sample consultation." : "Connect a microphone to record."}</p>
                  </div>
                  {stream && <LevelMeter level={level} bars={5} className="h-5 text-success" />}
                </div>
              )}

              <p className="text-xs text-fg-subtle">By continuing you confirm the client has heard this and agreed. The decision is saved with the time.</p>

              {error && (
                <Notice tone="danger" title="Couldn't continue">
                  {error}
                </Notice>
              )}
            </DialogBody>
            <DialogFooter className="justify-between">
              <Button variant="ghost" onClick={() => setStep("setup")} disabled={busy}>
                Back
              </Button>
              <div className="flex flex-wrap items-center justify-end gap-2">
                <Button variant="secondary" onClick={() => void decline()} disabled={busy}>
                  Client doesn't agree
                </Button>
                <Button variant="primary" onClick={() => void startSession(mode === "upload" ? "live_no_audio" : (mode as SessionType), stream)} loading={busy}>
                  {mode === "upload" ? "Client agrees. Transcribe" : "Client agrees. Start recording"}
                </Button>
              </div>
            </DialogFooter>
          </>
        )}

        {step === "declined" && (
          <>
            <DialogHeader icon={<ShieldCheck />} title="Recording will not start" description="The client did not agree, so nothing was captured. Their decision is saved in the case record." />
            <DialogBody>
              <p className="text-sm text-fg-muted">You can still note down the meeting yourself by dictating your own summary. No client audio is captured.</p>
              {error && (
                <Notice tone="danger" className="mt-3" title="Couldn't continue">
                  {error}
                </Notice>
              )}
            </DialogBody>
            <DialogFooter>
              <Button variant="ghost" onClick={() => onOpenChange(false)}>
                Close
              </Button>
              <Button variant="secondary" onClick={() => void dictateInstead()} loading={busy}>
                <PenLine /> Dictate notes instead
              </Button>
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}


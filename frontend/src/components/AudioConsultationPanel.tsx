"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Edit3,
  FileText,
  Lock,
  Mic,
  PauseCircle,
  Play,
  Radio,
  RefreshCw,
  Save,
  ShieldCheck,
  Sparkles,
  Square,
  Volume2,
} from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { apiFetch, formatTimeMMSS, getStoredToken, getWsBaseUrl } from "@/lib/api";
import { ConsultationItem, SummarySections, TranscriptSegment } from "@/lib/types";

type ConsentLang = "en" | "hi" | "te" | "mr" | "ta";

interface DraftSummaryResult {
  brief_id: string;
  consultation_id: string;
  summary_status: string;
  summary: string;
  summary_sections?: SummarySections;
  parties?: string[];
  provider?: string;
  ai_label?: string;
}

interface AudioConsultationPanelProps {
  caseId: string;
  caseLanguage: string;
  onSessionCompleted: () => void;
}

const CONSENT_TEXTS: Record<
  ConsentLang,
  { label: string; title: string; body: string; agree: string }
> = {
  en: {
    label: "English",
    title: "Client Recording & Transcription Consent",
    body: "With your permission, CaseSaathi will capture and structure today's consultation for accurate case notes. Audio playback is restricted strictly to the advocate conducting this session. Declining recording carries zero penalty.",
    agree: "I confirm the client has been informed and grants consent",
  },
  hi: {
    label: "हिन्दी (Hindi)",
    title: "ग्राहक रिकॉर्डिंग और ट्रांसक्रिप्शन सहमति",
    body: "आपकी अनुमति से, CaseSaathi सटीक कानूनी नोट्स बनाने के लिए आज की चर्चा को रिकॉर्ड या ट्रांसक्राइब करेगा। संग्रहीत ऑडियो केवल इस सत्र के अधिवक्ता के लिए ही उपलब्ध रहेगा। मना करने पर कोई नुकसान या दंड नहीं है।",
    agree: "मैं पुष्टि करता/करती हूँ कि ग्राहक ने सहमति दे दी है",
  },
  mr: {
    label: "मराठी (Marathi)",
    title: "अशील रेकॉर्डिंग आणि ट्रान्सक्रिप्शन संमती",
    body: "तुमच्या परवानगीने, अचूक कायदेशीर नोंदी तयार करण्यासाठी CaseSaathi आजची चर्चा रेकॉर्ड किंवा लिप्यंतरित करेल. जतन केलेला ऑडिओ केवळ या सत्राचे काम पाहणाऱ्या वकिलांसाठीच उपलब्ध राहील. नकार दिल्यास कोणताही दंड नाही.",
    agree: "मी पुष्टी करतो की अशीलाने संमती दिली आहे",
  },
  te: {
    label: "తెలుగు (Telugu)",
    title: "క్లయింట్ రికార్డింగ్ మరియు ట్రాన్స్క్రిప్షన్ సమ్మతి",
    body: "మీ అనుమతితో, ఖచ్చితమైన కేసు నోట్స్ కోసం CaseSaathi ఈ రోజు చర్చను రికార్డ్ లేదా ట్రాన్స్క్రైబ్ చేస్తుంది. ఆడియో ప్లేబ్యాక్ ఈ సెషన్ నిర్వహించే అడ్వకేట్‌కు మాత్రమే పరిమితం. తిరస్కరించినా ఎటువంటి అభ్యంతరం లేదు.",
    agree: "క్లయింట్ సమ్మతి ఇచ్చారని నేను నిర్ధారిస్తున్నాను",
  },
  ta: {
    label: "தமிழ் (Tamil)",
    title: "கட்சிதாரர் பதிவு மற்றும் உரைமாற்ற ஒப்புதல்",
    body: "உங்கள் அனுமதியுடன், துல்லியமான சட்டக் குறிப்புகளைத் தயாரிக்க CaseSaathi இன்றைய ஆலோசனையைப் பதிவு செய்து உரையாக மாற்றும். சேமிக்கப்பட்ட ஒலிப்பதிவு இந்த அமர்வை நடத்தும் வழக்கறிஞருக்கு மட்டுமே கிடைக்கும். மறுத்தால் எந்த பாதிப்பும் இல்லை.",
    agree: "கட்சிதாரர் ஒப்புதல் அளித்துள்ளார் என்பதை உறுதிப்படுத்துகிறேன்",
  },
};

export default function AudioConsultationPanel({
  caseId,
  caseLanguage,
  onSessionCompleted,
}: AudioConsultationPanelProps) {
  const { systemStatus } = useAuth();
  const [sessionType, setSessionType] = useState<
    "dictation" | "live_no_audio" | "full_recording"
  >("dictation");
  const initialLang: ConsentLang =
    caseLanguage === "te" ||
    caseLanguage === "hi" ||
    caseLanguage === "mr" ||
    caseLanguage === "ta"
      ? caseLanguage
      : "en";
  const [consentLang, setConsentLang] = useState<ConsentLang>(initialLang);
  const [consultation, setConsultation] = useState<ConsultationItem | null>(null);
  const [segments, setSegments] = useState<TranscriptSegment[]>([]);
  const [offTheRecord, setOffTheRecord] = useState(false);
  const [isMicActive, setIsMicActive] = useState(false);
  const [isSimulating, setIsSimulating] = useState(false);
  const [isProcessingStop, setIsProcessingStop] = useState(false);
  const [qualityBanner, setQualityBanner] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editingSegId, setEditingSegId] = useState<string | null>(null);
  const [editValue, setEditValue] = useState("");
  const [wsConnected, setWsConnected] = useState(false);
  const [draftSummary, setDraftSummary] = useState<DraftSummaryResult | null>(null);
  const [summaryDraftText, setSummaryDraftText] = useState("");
  const [guidanceNotes, setGuidanceNotes] = useState("");
  const [savingSummary, setSavingSummary] = useState(false);
  const [summarySavedNote, setSummarySavedNote] = useState<string | null>(null);
  const [regeneratingSummary, setRegeneratingSummary] = useState(false);
  const [confirmingSummary, setConfirmingSummary] = useState(false);
  const [showRawTranscript, setShowRawTranscript] = useState(false);

  const wsRef = useRef<WebSocket | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const processorRef = useRef<ScriptProcessorNode | null>(null);
  const offRecordRef = useRef(false);
  const pendingAudioRef = useRef<number[]>([]);

  useEffect(() => {
    offRecordRef.current = offTheRecord;
  }, [offTheRecord]);

  useEffect(() => {
    return () => {
      stopMicHardware();
      wsRef.current?.close();
    };
  }, []);

  const stopMicHardware = () => {
    processorRef.current?.disconnect();
    processorRef.current = null;
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    if (audioCtxRef.current && audioCtxRef.current.state !== "closed") {
      audioCtxRef.current.close().catch(() => {});
    }
    audioCtxRef.current = null;
    setIsMicActive(false);
  };

  const connectWebSocket = (consultId: string): Promise<WebSocket> => {
    return new Promise((resolve, reject) => {
      const token = getStoredToken() || "";
      const url = `${getWsBaseUrl()}/ws/consultations/${consultId}?token=${encodeURIComponent(
        token
      )}`;
      const ws = new WebSocket(url);
      ws.onopen = () => {
        setWsConnected(true);
        wsRef.current = ws;
        resolve(ws);
      };
      ws.onerror = () => {
        setWsConnected(false);
        reject(new Error("WebSocket connection failed"));
      };
      ws.onclose = () => {
        setWsConnected(false);
      };
      ws.onmessage = (evt) => {
        try {
          const msg = JSON.parse(evt.data);
          if (msg.type === "segment" && msg.segment) {
            setSegments((prev) => {
              if (prev.some((s) => s.id === msg.segment.id)) return prev;
              return [...prev, msg.segment];
            });
            if (msg.quality_alert) {
              setQualityBanner(msg.quality_alert);
            }
          } else if (msg.type === "quality_alert" && msg.alert) {
            setQualityBanner(msg.alert);
          } else if (msg.type === "simulation_complete") {
            setIsSimulating(false);
          } else if (msg.type === "processing_complete") {
            setIsProcessingStop(false);
            stopMicHardware();
            ws.close();
            if (msg.summary && msg.summary.brief_id) {
              const s = msg.summary as DraftSummaryResult;
              setDraftSummary(s);
              setSummaryDraftText(s.summary || "");
              setSummarySavedNote(null);
            } else {
              onSessionCompleted();
            }
          }
        } catch {
          // ignore malformed messages
        }
      };
    });
  };

  const handleStartSession = async () => {
    setError(null);
    try {
      const created = await apiFetch<ConsultationItem>(
        `/api/cases/${caseId}/consultations`,
        {
          method: "POST",
          body: JSON.stringify({
            session_type: sessionType,
            consent_language: consentLang,
          }),
        }
      );
      setConsultation(created);
      setSegments([]);
      setQualityBanner(null);
      setDraftSummary(null);
      setSummaryDraftText("");
      setGuidanceNotes("");
      setSummarySavedNote(null);
      setShowRawTranscript(false);

      // If dictation mode (default consent granted), open WS immediately
      if (created.consent_status === "granted") {
        await connectWebSocket(created.id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start consultation");
    }
  };

  const handleGrantConsent = async (statusValue: "granted" | "declined") => {
    if (!consultation) return;
    setError(null);
    try {
      const updated = await apiFetch<ConsultationItem>(
        `/api/consultations/${consultation.id}/consent`,
        {
          method: "POST",
          body: JSON.stringify({
            consent_status: statusValue,
            consent_language: consentLang,
          }),
        }
      );
      setConsultation(updated);
      if (statusValue === "granted") {
        await connectWebSocket(updated.id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save consent");
    }
  };

  const handleStartRealMic = async () => {
    if (!consultation) return;
    setError(null);
    try {
      let ws = wsRef.current;
      if (!ws || ws.readyState !== WebSocket.OPEN) {
        ws = await connectWebSocket(consultation.id);
      }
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

      pendingAudioRef.current = [];
      const flushNonSilentBuffer = (samples: number[]) => {
        const activeWs = wsRef.current;
        if (!activeWs || activeWs.readyState !== WebSocket.OPEN || samples.length < 8000) return;
        let sumSq = 0;
        for (let i = 0; i < samples.length; i++) {
          const norm = samples[i] / 32768;
          sumSq += norm * norm;
        }
        const rms = Math.sqrt(sumSq / samples.length);
        // Skip pure silence so no empty chunks hit Sarvam STT
        if (rms < 0.006) return;
        const int16 = new Int16Array(samples);
        activeWs.send(int16.buffer);
      };

      processor.onaudioprocess = (e) => {
        if (offRecordRef.current) return;
        const input = e.inputBuffer.getChannelData(0);
        const accum = pendingAudioRef.current;
        for (let i = 0; i < input.length; i++) {
          const clamped = Math.max(-1, Math.min(1, input[i]));
          accum.push(clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff);
        }
        // Buffer ~5s chunks (80000 samples @ 16kHz) for full-sentence accuracy
        if (accum.length >= 80000) {
          flushNonSilentBuffer(accum.splice(0, 80000));
        }
      };

      source.connect(processor);
      processor.connect(silentGain);
      silentGain.connect(ctx.destination);
      setIsMicActive(true);
    } catch {
      setError(
        "Microphone unavailable or permission denied. Use 'Simulate Live Consultation' to test streaming."
      );
    }
  };

  const handleSimulateLiveStream = async () => {
    if (!consultation) return;
    setError(null);
    try {
      let ws = wsRef.current;
      if (!ws || ws.readyState !== WebSocket.OPEN) {
        ws = await connectWebSocket(consultation.id);
      }
      setIsSimulating(true);
      ws.send(
        JSON.stringify({
          action: "simulate_demo",
          language: caseLanguage || consentLang,
        })
      );
    } catch (err) {
      setIsSimulating(false);
      setError(err instanceof Error ? err.message : "Failed to start simulation");
    }
  };

  const handleToggleOffTheRecord = () => {
    const nextVal = !offTheRecord;
    setOffTheRecord(nextVal);
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(
        JSON.stringify({ action: "off_the_record", enabled: nextVal })
      );
    }
  };

  const handleStopAndProcess = async () => {
    if (!consultation) return;
    setIsProcessingStop(true);
    // Flush any remaining non-silent mic buffer before stopping
    const leftover = pendingAudioRef.current.splice(0);
    if (
      leftover.length >= 8000 &&
      wsRef.current &&
      wsRef.current.readyState === WebSocket.OPEN
    ) {
      let sumSq = 0;
      for (let i = 0; i < leftover.length; i++) {
        const norm = leftover[i] / 32768;
        sumSq += norm * norm;
      }
      if (Math.sqrt(sumSq / leftover.length) >= 0.008) {
        wsRef.current.send(new Int16Array(leftover).buffer);
        await new Promise((r) => setTimeout(r, 400));
      }
    }
    stopMicHardware();
    try {
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ action: "stop" }));
      } else {
        const summaryRes = await apiFetch<DraftSummaryResult>(
          `/api/consultations/${consultation.id}/stop`,
          {
            method: "POST",
          }
        );
        setIsProcessingStop(false);
        if (summaryRes && summaryRes.brief_id) {
          setDraftSummary(summaryRes);
          setSummaryDraftText(summaryRes.summary || "");
          setSummarySavedNote(null);
        } else {
          onSessionCompleted();
        }
      }
    } catch (err) {
      setIsProcessingStop(false);
      setError(err instanceof Error ? err.message : "Failed to process consultation");
    }
  };

  const handleSaveSummaryDraft = async () => {
    if (!draftSummary) return;
    setSavingSummary(true);
    setError(null);
    setSummarySavedNote(null);
    try {
      const updated = await apiFetch<DraftSummaryResult>(
        `/api/briefs/${draftSummary.brief_id}/summary`,
        {
          method: "PATCH",
          body: JSON.stringify({ summary: summaryDraftText }),
        }
      );
      setDraftSummary({ ...draftSummary, summary: updated.summary });
      setSummaryDraftText(updated.summary);
      setSummarySavedNote("Edits saved to draft summary.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save summary edit");
    } finally {
      setSavingSummary(false);
    }
  };

  const handleRegenerateSummary = async () => {
    if (!draftSummary) return;
    setRegeneratingSummary(true);
    setError(null);
    setSummarySavedNote(null);
    try {
      const regenerated = await apiFetch<DraftSummaryResult>(
        `/api/briefs/${draftSummary.brief_id}/regenerate-summary`,
        {
          method: "POST",
          body: JSON.stringify({ guidance_notes: guidanceNotes.trim() || null }),
        }
      );
      setDraftSummary(regenerated);
      setSummaryDraftText(regenerated.summary || "");
      setSummarySavedNote("Coherent case summary regenerated.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to regenerate summary");
    } finally {
      setRegeneratingSummary(false);
    }
  };

  const handleConfirmSummaryAndSnapshot = async () => {
    if (!draftSummary) return;
    setConfirmingSummary(true);
    setError(null);
    try {
      await apiFetch(`/api/briefs/${draftSummary.brief_id}/confirm`, {
        method: "POST",
        body: JSON.stringify({ summary: summaryDraftText }),
      });
      setDraftSummary(null);
      setConsultation(null);
      setSegments([]);
      onSessionCompleted();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to confirm summary");
    } finally {
      setConfirmingSummary(false);
    }
  };

  const handleSaveInlineEdit = async (seg: TranscriptSegment) => {
    if (!consultation) return;
    const updated = await apiFetch<TranscriptSegment>(
      `/api/consultations/${consultation.id}/segments/${seg.id}`,
      {
        method: "PATCH",
        body: JSON.stringify({ edited_text: editValue }),
      }
    );
    setSegments((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
    setEditingSegId(null);
  };

  // Phase 1: Mode Selector before session creation
  if (!consultation) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-4 flex items-center justify-between">
          <div>
            <h3 className="text-lg font-bold text-slate-900">
              Start New Voice Session
            </h3>
            <p className="text-sm text-slate-600">
              Select capture mode before starting. Hindi, Marathi, Telugu, Tamil, English &amp; code-switching supported.
            </p>
          </div>
          <span className="rounded-full bg-navy-900 px-3 py-1 text-xs font-semibold text-amber-300">
            Step 1 • Voice Input
          </span>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          {[
            {
              id: "dictation" as const,
              title: "Advocate Dictation (Default)",
              desc: "Advocate dictates case summary or notes. No client audio captured.",
              badge: "Fastest",
            },
            {
              id: "live_no_audio" as const,
              title: "Live Transcript, No Audio Kept",
              desc: "Client dialogue transcribed live and audio immediately discarded.",
              badge: "Privacy-First",
            },
            {
              id: "full_recording" as const,
              title: "Full Recording",
              desc: "Stores audio + transcript. Strictly requires localized client consent.",
              badge: "Consent-Gated",
            },
          ].map((opt) => (
            <button
              key={opt.id}
              type="button"
              onClick={() => setSessionType(opt.id)}
              className={`flex flex-col items-start rounded-2xl border-2 p-4 text-left transition ${
                sessionType === opt.id
                  ? "border-navy-900 bg-slate-50 shadow-sm"
                  : "border-slate-200 bg-white hover:border-slate-300"
              }`}
            >
              <span className="mb-2 rounded-md bg-amber-100 px-2 py-0.5 text-[11px] font-bold text-amber-900">
                {opt.badge}
              </span>
              <span className="text-sm font-bold text-slate-900">{opt.title}</span>
              <span className="mt-1 text-xs leading-relaxed text-slate-600">
                {opt.desc}
              </span>
            </button>
          ))}
        </div>

        {error && (
          <div className="mt-4 rounded-xl border border-red-200 bg-red-50 px-4 py-2 text-sm text-red-700">
            {error}
          </div>
        )}

        <div className="mt-5 flex justify-end">
          <button
            type="button"
            onClick={handleStartSession}
            className="flex min-h-[48px] items-center gap-2 rounded-xl bg-navy-900 px-6 py-3 text-sm font-bold text-white shadow hover:bg-navy-800"
          >
            <Mic className="h-5 w-5 text-amber-400" />
            Initialize Session
          </button>
        </div>
      </div>
    );
  }

  // Phase 2: Localized Consent Gate (blocks capture until granted)
  const isLocked =
    consultation.session_type !== "dictation" &&
    consultation.consent_status !== "granted";

  if (isLocked) {
    const copy = CONSENT_TEXTS[consentLang];
    return (
      <div className="rounded-2xl border-2 border-amber-400 bg-white p-6 shadow-md">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 text-amber-800">
            <Lock className="h-6 w-6" />
            <h3 className="text-lg font-bold text-slate-900">
              Consent Gate — Capture Locked
            </h3>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {(["en", "hi", "mr", "te", "ta"] as const).map((lang) => (
              <button
                key={lang}
                type="button"
                onClick={() => setConsentLang(lang)}
                className={`min-h-[38px] rounded-lg px-3 py-1 text-xs font-bold ${
                  consentLang === lang
                    ? "bg-navy-900 text-white"
                    : "border border-slate-300 bg-slate-50 text-slate-700"
                }`}
              >
                {CONSENT_TEXTS[lang].label}
              </button>
            ))}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
          <h4 className="mb-1.5 text-base font-bold text-slate-900">{copy.title}</h4>
          <p className="text-sm leading-relaxed text-slate-700">{copy.body}</p>
        </div>

        {consultation.consent_status === "declined" && (
          <div className="mt-3 rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-sm font-medium text-red-800">
            Client declined recording. Capture remains locked. You may switch to
            Advocate Dictation or record consent if they change their mind.
          </div>
        )}

        <div className="mt-5 flex flex-wrap items-center justify-end gap-3">
          <button
            type="button"
            onClick={() => handleGrantConsent("declined")}
            className="min-h-[46px] rounded-xl border border-slate-300 px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-100"
          >
            Client Declined
          </button>
          <button
            type="button"
            onClick={() => handleGrantConsent("granted")}
            className="flex min-h-[46px] items-center gap-2 rounded-xl bg-emerald-700 px-5 py-2 text-sm font-bold text-white hover:bg-emerald-800"
          >
            <ShieldCheck className="h-5 w-5" />
            {copy.agree}
          </button>
        </div>
      </div>
    );
  }

  // Phase 4 (Steps 2 & 3): Coherent AI Case Summary Review & Confirmation Gate
  if (draftSummary) {
    const sections = draftSummary.summary_sections;
    return (
      <div className="space-y-4 rounded-2xl border-2 border-navy-900 bg-white p-6 shadow-md">
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 pb-4">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-full bg-navy-900 px-3 py-1 text-xs font-bold text-amber-300">
                Steps 2 &amp; 3 • Review &amp; Confirm Summary
              </span>
              <span className="rounded-full bg-amber-100 px-3 py-1 text-xs font-bold text-amber-900">
                {draftSummary.ai_label || "AI-assisted: advocate to verify"}
              </span>
            </div>
            <h3 className="mt-2 text-lg font-extrabold text-slate-900">
              AI Case Summary — Review Before Generating Case Snapshot
            </h3>
            <p className="mt-0.5 text-xs text-slate-600">
              Review the coherent summary generated from the whole consultation. Edit or add missing
              details, optionally regenerate with notes, then confirm to extract the 12-part Case
              Snapshot &amp; Legal Facts.
            </p>
          </div>
          <button
            type="button"
            onClick={() => {
              setDraftSummary(null);
              setConsultation(null);
              onSessionCompleted();
            }}
            className="rounded-xl border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            Save Draft &amp; Close Session
          </button>
        </div>

        {error && (
          <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-sm text-red-700">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {summarySavedNote && (
          <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2 text-xs font-bold text-emerald-900">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>{summarySavedNote}</span>
          </div>
        )}

        <div>
          <label className="mb-1.5 flex items-center justify-between text-xs font-bold uppercase tracking-wide text-slate-700">
            <span>Coherent Case Narrative (Editable)</span>
            <span className="font-normal normal-case text-slate-500">
              Modify any inaccuracies or add missing context directly below
            </span>
          </label>
          <textarea
            rows={7}
            value={summaryDraftText}
            onChange={(e) => setSummaryDraftText(e.target.value)}
            className="w-full rounded-xl border border-slate-300 p-3.5 text-sm leading-relaxed text-slate-900 focus:border-navy-900 focus:outline-none"
          />
          <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
            <button
              type="button"
              disabled={savingSummary || !summaryDraftText.trim()}
              onClick={handleSaveSummaryDraft}
              className="inline-flex min-h-[38px] items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-1.5 text-xs font-bold text-slate-800 hover:bg-slate-50 disabled:opacity-50"
            >
              <Save className="h-3.5 w-3.5 text-navy-900" />
              {savingSummary ? "Saving..." : "Save Edits to Draft"}
            </button>

            <div className="flex flex-1 flex-wrap items-center justify-end gap-2">
              <input
                type="text"
                placeholder="Optional AI guidance note (e.g., highlight 2015 sale deed & urgent stay)"
                value={guidanceNotes}
                onChange={(e) => setGuidanceNotes(e.target.value)}
                className="min-w-[220px] flex-1 max-w-md rounded-xl border border-slate-300 px-3 py-1.5 text-xs"
              />
              <button
                type="button"
                disabled={regeneratingSummary}
                onClick={handleRegenerateSummary}
                className="inline-flex min-h-[38px] items-center gap-1.5 rounded-xl border border-amber-400 bg-amber-50 px-3.5 py-1.5 text-xs font-bold text-amber-950 hover:bg-amber-100 disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${regeneratingSummary ? "animate-spin" : ""}`} />
                {regeneratingSummary ? "Regenerating..." : "Regenerate Summary"}
              </button>
            </div>
          </div>
        </div>

        {sections && (
          <div className="grid grid-cols-1 gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 md:grid-cols-2">
            <div>
              <p className="text-[11px] font-bold uppercase text-slate-500">
                Nature of Dispute &amp; Stage
              </p>
              <p className="mt-1 text-xs font-bold text-slate-900">
                {sections.nature_of_dispute}
              </p>
              <p className="mt-0.5 text-xs text-slate-600">{sections.current_stage}</p>
            </div>
            <div>
              <p className="text-[11px] font-bold uppercase text-slate-500">
                Parties Overview
              </p>
              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs text-slate-800">
                {sections.parties_overview.map((p, idx) => (
                  <li key={idx}>{p}</li>
                ))}
              </ul>
            </div>
            <div>
              <p className="text-[11px] font-bold uppercase text-slate-500">
                Key Allegations &amp; Claims
              </p>
              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs text-slate-800">
                {sections.key_allegations_and_claims.map((c, idx) => (
                  <li key={idx}>{c}</li>
                ))}
              </ul>
            </div>
            <div>
              <p className="text-[11px] font-bold uppercase text-slate-500">
                Evidence Mentioned
              </p>
              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs text-slate-800">
                {sections.evidence_mentioned.map((ev, idx) => (
                  <li key={idx}>{ev}</li>
                ))}
              </ul>
            </div>
          </div>
        )}

        {/* Collapsible Original Transcript for Full Context Preservation */}
        <div className="rounded-xl border border-slate-200 bg-white">
          <button
            type="button"
            onClick={() => setShowRawTranscript((v) => !v)}
            className="flex w-full items-center justify-between px-4 py-2.5 text-left text-xs font-bold text-slate-700 hover:bg-slate-50"
          >
            <span className="flex items-center gap-2">
              <FileText className="h-4 w-4 text-navy-900" />
              Original Transcript Preserved ({segments.length} segments)
            </span>
            {showRawTranscript ? (
              <ChevronUp className="h-4 w-4" />
            ) : (
              <ChevronDown className="h-4 w-4" />
            )}
          </button>
          {showRawTranscript && (
            <div className="max-h-56 space-y-2 overflow-y-auto border-t border-slate-200 p-3 text-xs">
              {segments.map((seg) => (
                <div key={seg.id} className="rounded-lg bg-slate-50 p-2">
                  <div className="mb-0.5 font-bold text-slate-600">
                    {seg.source_segment_id} • {seg.speaker} ({seg.language}) •{" "}
                    {formatTimeMMSS(seg.start_time)}–{formatTimeMMSS(seg.end_time)}
                  </div>
                  <div className="text-slate-900">{seg.display_text}</div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center justify-end gap-3 border-t border-slate-200 pt-4">
          <button
            type="button"
            disabled={confirmingSummary || !summaryDraftText.trim()}
            onClick={handleConfirmSummaryAndSnapshot}
            className="flex min-h-[48px] items-center gap-2 rounded-xl bg-emerald-700 px-6 py-2.5 text-sm font-bold text-white shadow hover:bg-emerald-800 disabled:opacity-50"
          >
            <CheckCircle2 className="h-5 w-5" />
            {confirmingSummary
              ? "Extracting 12-Part Case Snapshot..."
              : "Confirm Summary & Generate Case Snapshot"}
          </button>
        </div>
      </div>
    );
  }

  // Phase 3: Live Session Interface
  return (
    <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      {/* Live Control Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-4">
        <div className="flex flex-wrap items-center gap-3">
          <span
            className={`inline-flex items-center gap-2 rounded-full px-3.5 py-1.5 text-xs font-bold ${
              offTheRecord
                ? "bg-amber-100 text-amber-900"
                : isMicActive || isSimulating
                ? "bg-red-600 text-white"
                : "bg-navy-900 text-white"
            }`}
          >
            <Radio
              className={`h-3.5 w-3.5 ${
                !offTheRecord && (isMicActive || isSimulating) ? "animate-pulse" : ""
              }`}
            />
            {offTheRecord
              ? "OFF THE RECORD (Paused)"
              : isMicActive
              ? "LIVE MIC CAPTURING"
              : isSimulating
              ? "STREAMING DEMO CAPTIONS"
              : "SESSION READY"}
          </span>

          <span className="rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-700">
            Mode: {consultation.session_type.replaceAll("_", " ")}
          </span>
          {consultation.consent_timestamp_utc && (
            <span className="inline-flex items-center gap-1 rounded-lg bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-800">
              <CheckCircle2 className="h-3.5 w-3.5" />
              Consent ({consultation.consent_language?.toUpperCase()})
            </span>
          )}
          {wsConnected && (
            <span className="text-[11px] font-medium text-emerald-700">
              • WS Live
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={isMicActive ? stopMicHardware : handleStartRealMic}
            className={`flex min-h-[44px] items-center gap-2 rounded-xl px-4 py-2 text-xs font-bold transition ${
              isMicActive
                ? "bg-red-600 text-white hover:bg-red-700"
                : "border border-slate-300 bg-white text-slate-800 hover:bg-slate-100"
            }`}
          >
            <Mic className="h-4 w-4" />
            {isMicActive ? "Stop Mic" : "Capture Mic"}
          </button>

          <button
            type="button"
            disabled={isSimulating}
            onClick={handleSimulateLiveStream}
            className="flex min-h-[44px] items-center gap-2 rounded-xl bg-amber-500 px-4 py-2 text-xs font-bold text-navy-950 hover:bg-amber-400 disabled:opacity-50"
          >
            <Play className="h-4 w-4" />
            {isSimulating
              ? "Streaming..."
              : "Simulate Live Consultation (Demo Stream)"}
          </button>

          <button
            type="button"
            onClick={handleToggleOffTheRecord}
            className={`flex min-h-[44px] items-center gap-1.5 rounded-xl border px-3.5 py-2 text-xs font-bold ${
              offTheRecord
                ? "border-amber-500 bg-amber-100 text-amber-950"
                : "border-slate-300 bg-white text-slate-700 hover:bg-slate-100"
            }`}
          >
            <PauseCircle className="h-4 w-4" />
            {offTheRecord ? "Resume On Record" : "Off the Record"}
          </button>

          <button
            type="button"
            disabled={isProcessingStop || segments.length === 0}
            onClick={handleStopAndProcess}
            className="flex min-h-[44px] items-center gap-2 rounded-xl bg-navy-900 px-4 py-2 text-xs font-bold text-white hover:bg-navy-800 disabled:opacity-40"
          >
            <Square className="h-3.5 w-3.5 fill-current text-amber-400" />
            {isProcessingStop ? "Generating AI Case Summary..." : "Stop & Generate Case Summary"}
          </button>
        </div>
      </div>

      {/* Demo Mode Info Notice */}
      {systemStatus?.demo_mode && (
        <div className="rounded-xl border border-sky-200 bg-sky-50 px-4 py-2.5 text-xs text-sky-950">
          <strong>Demo Mode (no API keys set):</strong> Use{" "}
          <strong>Simulate Live Consultation</strong> for scripted HI-EN / MR-EN / TE-EN / TA-EN
          captions. If you use <strong>Capture Mic</strong> without{" "}
          <code>SARVAM_API_KEY</code> or <code>GEMINI_API_KEY</code> in{" "}
          <code>.env</code>, the backend checks audio volume/SNR locally and
          returns sample template transcripts instead of transcribing spoken words.
        </div>
      )}

      {/* Audio Quality Alert Banner */}
      {qualityBanner && (
        <div className="flex items-center justify-between rounded-xl border border-amber-300 bg-amber-50 px-4 py-2.5 text-sm font-medium text-amber-950">
          <div className="flex items-center gap-2">
            <Volume2 className="h-4 w-4 text-amber-700" />
            <span>{qualityBanner}</span>
          </div>
          <button
            type="button"
            onClick={() => setQualityBanner(null)}
            className="text-xs font-bold text-amber-800 underline"
          >
            Dismiss
          </button>
        </div>
      )}

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-sm text-red-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Live Captions List */}
      <div className="custom-scroll max-h-[420px] space-y-3 overflow-y-auto rounded-xl border border-slate-200 bg-slate-50 p-4">
        {segments.length === 0 ? (
          <div className="py-10 text-center text-sm text-slate-500">
            Click{" "}
            <strong className="text-slate-800">
              “Simulate Live Consultation (Demo Stream)”
            </strong>{" "}
            or <strong className="text-slate-800">“Capture Mic”</strong> to start
            streaming multilingual captions.
          </div>
        ) : (
          segments.map((seg) => {
            const isGap = seg.original_text.includes("[OFF THE RECORD");
            if (isGap) {
              return (
                <div
                  key={seg.id}
                  className="flex items-center justify-center rounded-lg border border-dashed border-amber-400 bg-amber-50 py-2 text-xs font-bold tracking-wide text-amber-900"
                >
                  [OFF THE RECORD GAP] — Capture Paused at{" "}
                  {formatTimeMMSS(seg.start_time)}
                </div>
              );
            }

            return (
              <div
                key={seg.id}
                className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm"
              >
                <div className="mb-1.5 flex flex-wrap items-center gap-2">
                  <span className="rounded bg-slate-200 px-2 py-0.5 text-[11px] font-bold text-slate-800">
                    {seg.source_segment_id} • {formatTimeMMSS(seg.start_time)}–
                    {formatTimeMMSS(seg.end_time)}
                  </span>
                  <span
                    className={`rounded px-2 py-0.5 text-[11px] font-bold ${
                      seg.speaker === "Advocate"
                        ? "bg-navy-900 text-white"
                        : "bg-sky-100 text-sky-900"
                    }`}
                  >
                    {seg.speaker}
                  </span>
                  <span className="rounded bg-amber-100 px-2 py-0.5 text-[11px] font-bold text-amber-900">
                    {seg.language}
                  </span>
                  {seg.quality_alert && (
                    <span className="rounded bg-red-100 px-2 py-0.5 text-[11px] font-semibold text-red-800">
                      ⚠ {seg.quality_alert}
                    </span>
                  )}

                  <button
                    type="button"
                    onClick={() => {
                      setEditingSegId(seg.id);
                      setEditValue(seg.edited_text || seg.original_text);
                    }}
                    className="ml-auto inline-flex items-center gap-1 text-xs font-semibold text-slate-500 hover:text-slate-900"
                  >
                    <Edit3 className="h-3.5 w-3.5" />
                    Inline Edit
                  </button>
                </div>

                <p className="text-sm font-medium text-slate-900">
                  {seg.original_text}
                </p>

                {seg.translated_text &&
                  seg.translated_text !== seg.original_text && (
                    <p className="mt-1 text-xs text-slate-600">
                      <span className="font-semibold text-slate-700">EN:</span>{" "}
                      {seg.translated_text}
                    </p>
                  )}

                {seg.edited_text && (
                  <p className="mt-1.5 rounded-lg bg-emerald-50 px-2.5 py-1 text-xs text-emerald-900">
                    <span className="font-bold">Advocate Edit:</span>{" "}
                    {seg.edited_text}
                  </p>
                )}

                {editingSegId === seg.id && (
                  <div className="mt-2 space-y-2 border-t border-slate-100 pt-2">
                    <textarea
                      value={editValue}
                      onChange={(e) => setEditValue(e.target.value)}
                      rows={2}
                      className="w-full rounded-lg border border-slate-300 p-2 text-sm"
                    />
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={() => handleSaveInlineEdit(seg)}
                        className="rounded-lg bg-navy-900 px-3 py-1 text-xs font-semibold text-white"
                      >
                        Save Edit (Preserves Original)
                      </button>
                      <button
                        type="button"
                        onClick={() => setEditingSegId(null)}
                        className="rounded-lg border border-slate-300 px-3 py-1 text-xs font-semibold text-slate-700"
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>

      {segments.length > 0 && (
        <div className="flex items-center justify-between rounded-xl bg-slate-100 px-4 py-2.5 text-xs text-slate-700">
          <span className="flex items-center gap-1.5 font-medium">
            <Sparkles className="h-4 w-4 text-amber-600" />
            Captured {segments.length} segments. Click “Stop &amp; Generate Case Summary” to
            review a coherent narrative summary before extracting the 12-part Snapshot.
          </span>
        </div>
      )}
    </div>
  );
}

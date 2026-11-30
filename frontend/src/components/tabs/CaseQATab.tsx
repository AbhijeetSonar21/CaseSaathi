"use client";

import React, { useState } from "react";
import { AlertCircle, BookOpen, MessageSquare, Send, ShieldCheck } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { QAResponse } from "@/lib/types";
import VoiceDictateButton from "@/components/VoiceDictateButton";

interface CaseQATabProps {
  caseId: string;
  caseTitle: string;
  caseLanguage?: string;
}

interface QAEntry {
  question: string;
  response: QAResponse;
}

const SAMPLE_QUESTIONS = [
  "What is the FIR number and police station?",
  "How much area was encroached and when?",
  "What is the pending rent amount and monthly rent?",
  "What is the client's passport number?",
];

export default function CaseQATab({
  caseId,
  caseTitle,
  caseLanguage,
}: CaseQATabProps) {
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [history, setHistory] = useState<QAEntry[]>([]);
  const [error, setError] = useState<string | null>(null);

  const handleAsk = async (qOverride?: string) => {
    const query = (qOverride ?? question).trim();
    if (!query) return;
    setAsking(true);
    setError(null);
    try {
      const res = await apiFetch<QAResponse>(`/api/cases/${caseId}/qa`, {
        method: "POST",
        body: JSON.stringify({ question: query }),
      });
      setHistory((prev) => [{ question: query, response: res }, ...prev]);
      if (!qOverride) setQuestion("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Q&A query failed");
    } finally {
      setAsking(false);
    }
  };

  return (
    <div className="space-y-5">
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-lg font-bold text-slate-900">
              Grounded Case Q&amp;A
            </h3>
            <p className="text-xs text-slate-600">
              Strictly scoped to <span className="font-semibold">{caseTitle}</span>{" "}
              (Zero Cross-Case Leakage • Cosine Threshold ≥ 0.72).
            </p>
          </div>
          <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-3 py-1 text-xs font-bold text-amber-950">
            <ShieldCheck className="h-3.5 w-3.5" />
            AI-assisted: advocate to verify
          </span>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            handleAsk();
          }}
          className="flex flex-wrap items-start gap-2"
        >
          <input
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask or dictate a question grounded strictly in this case's transcripts & documents..."
            className="min-w-[220px] flex-1 rounded-xl border border-slate-300 px-4 py-2.5 text-sm"
          />
          <VoiceDictateButton
            contextHint="qa"
            languageHint={caseLanguage}
            label="Dictate"
            onTranscript={(text) => setQuestion(text)}
          />
          <button
            type="submit"
            disabled={asking || !question.trim()}
            className="flex min-h-[44px] items-center gap-2 rounded-xl bg-navy-900 px-5 py-2 text-sm font-bold text-white hover:bg-navy-800 disabled:opacity-40"
          >
            <Send className="h-4 w-4 text-amber-400" />
            {asking ? "Searching..." : "Ask"}
          </button>
        </form>

        <div className="mt-3 flex flex-wrap gap-2">
          {SAMPLE_QUESTIONS.map((sq) => (
            <button
              key={sq}
              type="button"
              onClick={() => handleAsk(sq)}
              className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"
            >
              {sq}
            </button>
          ))}
        </div>

        {error && (
          <div className="mt-3 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">
            {error}
          </div>
        )}
      </div>

      {/* Q&A History */}
      <div className="space-y-4">
        {history.map((item, idx) => (
          <div
            key={idx}
            className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm"
          >
            <div className="mb-2 flex items-center gap-2 text-sm font-bold text-navy-900">
              <MessageSquare className="h-4 w-4 text-amber-600" />
              {item.question}
            </div>

            {item.response.found_in_records ? (
              <div className="space-y-3">
                <p className="rounded-xl bg-slate-50 p-3.5 text-sm leading-relaxed text-slate-900">
                  {item.response.answer}
                </p>
                {item.response.citations.length > 0 && (
                  <div className="space-y-2">
                    <div className="text-xs font-bold uppercase tracking-wider text-slate-500">
                      Source Citations
                    </div>
                    {item.response.citations.map((cit, cIdx) => (
                      <div
                        key={cIdx}
                        className="flex flex-col gap-1 rounded-xl border border-amber-200 bg-amber-50/50 p-3 text-xs"
                      >
                        <div className="flex items-center gap-2 font-bold text-amber-950">
                          <BookOpen className="h-3.5 w-3.5" />
                          <span>
                            [{cit.source_label}, {cit.location}] ({cit.source_type})
                          </span>
                        </div>
                        <p className="italic text-slate-700">“{cit.quote}”</p>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ) : (
              <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 p-3.5 text-sm font-bold text-red-800">
                <AlertCircle className="h-5 w-5 shrink-0" />
                <span>{item.response.answer}</span>
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

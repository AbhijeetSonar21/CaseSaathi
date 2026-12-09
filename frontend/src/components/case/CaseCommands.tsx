"use client";

import * as React from "react";
import { usePathname, useRouter } from "next/navigation";
import { MessageSquareText, Mic } from "lucide-react";
import { CommandGroup, CommandItem } from "@/components/ui";
import { askAssistant } from "./assistant/scope";
import { SECTIONS } from "./sections";

const QUESTION_START = /^(who|whom|whose|what|when|where|why|how|which|is|are|was|were|did|does|do|can|could|क्या|कौन|कब|कहाँ|कहां|कैसे|कितना|कितने|काय|कोण|केव्हा|कुठे|कसे|ఏమి|ఎవరు|ఎప్పుడు|ఎక్కడ|ఎలా)(\s|$)/i;

/**
 * "This case" entries for the command bar: ask a question, record a consultation, and jump to any section.
 * Shown only while a case is open. Sections come from the one list the case navigation uses, so a new section
 * appears here without any change.
 */
export function CaseCommandGroup({ query, onDone }: { query: string; onDone: () => void }) {
  const pathname = usePathname();
  const router = useRouter();
  const match = /^\/cases\/([^/?#]+)/.exec(pathname || "");
  if (!match) return null;
  const caseId = match[1];
  const question = query.trim();
  const go = (path: string) => {
    onDone();
    router.push(`/cases/${caseId}${path}`);
  };

  // A sentence that reads like a question goes first; a word that names a section ("insights") must not be taken for one.
  const asksFirst = QUESTION_START.test(question) || /[?？]\s*$/.test(question);
  const askTyped =
    question.length >= 2 ? (
      <CommandItem
        key="ask-typed"
        value={`__run__ ask ${question}`}
        forceMount
        onSelect={() => {
          onDone();
          askAssistant(question);
        }}
      >
        <MessageSquareText />
        <span className="min-w-0 flex-1 truncate">
          Ask this case: <span className="text-fg-muted">“{question}”</span>
        </span>
      </CommandItem>
    ) : null;

  const askGroup = askTyped && (
    <CommandGroup heading="Ask" forceMount>
      {askTyped}
    </CommandGroup>
  );

  return (
    <>
      {asksFirst && askGroup}
      <CommandGroup heading="This case">
      <CommandItem
        value="ask about this case question assistant chat"
        onSelect={() => {
          onDone();
          askAssistant();
        }}
      >
        <MessageSquareText />
        <span className="flex-1">Ask about this case</span>
        <span className="text-xs text-fg-faint">⌘J</span>
      </CommandItem>
      <CommandItem value="record consultation start recording dictate" onSelect={() => go("?tab=consultations&start=1")}>
        <Mic /> Record a consultation
      </CommandItem>
      {SECTIONS.map((s) => {
        const Icon = s.icon;
        return (
          <CommandItem key={s.id} value={`open ${s.label} ${s.id.replace(/_/g, " ")} ${s.description}`} onSelect={() => go(`?tab=${s.id}`)}>
            <Icon /> Go to {s.label}
          </CommandItem>
        );
      })}
      </CommandGroup>
      {!asksFirst && askGroup}
    </>
  );
}

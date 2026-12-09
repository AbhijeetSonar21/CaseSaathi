"use client";

import * as React from "react";
import { FilePen, FolderUp, ListPlus, MessageSquareText, UserRoundCheck } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { Button } from "@/components/ui";
import { useCase } from "@/components/case/CaseContext";
import type { SectionId } from "@/components/case/sections";

interface Action {
  key: string;
  label: string;
  icon: React.ReactNode;
  section: SectionId;
  show: boolean;
}

/** One row of the things advocates do most on a matter, each one opening where it is done. */
/** Who does what: the order follows the person's day, so the first button is usually the one they want. */
const ORDER: Record<string, string[]> = {
  senior_advocate: ["draft", "update", "handover", "task", "upload"],
  junior_advocate: ["task", "draft", "upload", "update", "handover"],
  paralegal: ["upload", "task", "draft", "update", "handover"],
};

/** One row of the things advocates do most on a matter, each one opening where it is done. */
export function QuickActions({ canChange }: { canChange: boolean }) {
  const { setSection } = useCase();
  const { user, can: canDo } = useAuth();
  const actions: Action[] = [
    { key: "task", label: "Add a task", icon: <ListPlus />, section: "tasks", show: canChange },
    { key: "upload", label: "Upload documents", icon: <FolderUp />, section: "documents", show: canChange },
    { key: "draft", label: "Draft a document", icon: <FilePen />, section: "drafting", show: canChange },
    { key: "handover", label: "Hand over", icon: <UserRoundCheck />, section: "handover", show: canChange && canDo("write_handovers") },
    { key: "update", label: "Client update", icon: <MessageSquareText />, section: "client_updates", show: canChange && canDo("write_client_updates") },
  ];
  const order = ORDER[user?.role ?? ""] ?? ORDER.senior_advocate;
  const visible = actions.filter((a) => a.show).sort((x, y) => order.indexOf(x.key) - order.indexOf(y.key));
  if (visible.length === 0) return null;
  return (
    <div role="group" aria-label="Quick actions" className="flex flex-wrap items-center gap-2">
      {visible.map((a) => (
        <Button key={a.key} variant="secondary" size="sm" onClick={() => setSection(a.section)}>
          {a.icon}
          {a.label}
        </Button>
      ))}
    </div>
  );
}

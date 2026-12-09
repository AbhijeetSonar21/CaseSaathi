"use client";

import * as React from "react";
import { createPortal } from "react-dom";

/**
 * Sections render their primary actions (e.g. "New draft", "Add hearing") next to the
 * section title that CaseWorkspace draws. Wrap them in <SectionActions> anywhere inside the
 * section; they are portaled into the title row so every section looks the same.
 */
const SlotContext = React.createContext<HTMLElement | null>(null);

export function SectionActionsSlotProvider({ node, children }: { node: HTMLElement | null; children: React.ReactNode }) {
  return <SlotContext.Provider value={node}>{children}</SlotContext.Provider>;
}

export function SectionActions({ children }: { children: React.ReactNode }) {
  const node = React.useContext(SlotContext);
  if (!node) return null;
  return createPortal(children, node);
}

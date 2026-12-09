"use client";

import * as React from "react";
import { SourceChip } from "../assistant/SourceChip";
import { cn } from "@/lib/utils";
import { numbered, type InsightCitation } from "./types";

/** The records an item rests on, as small chips. Hover (or tap) shows the quoted words; click opens the record. */
export function Sources({ citations, className }: { citations: InsightCitation[] | undefined | null; className?: string }) {
  const list = numbered(citations);
  if (list.length === 0) return null;
  return (
    <div className={cn("flex flex-wrap items-center gap-1.5", className)}>
      {list.map((c) => (
        <SourceChip key={`${c.marker}:${c.source_type}:${c.source_id ?? c.source_label}`} citation={c} />
      ))}
    </div>
  );
}

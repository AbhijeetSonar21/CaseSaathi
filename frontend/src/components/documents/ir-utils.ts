import type {
  AnnexureItem,
  DocBlock,
  DocFinding,
  DocIR,
  DocRun,
  HeadingBlock,
  NumberedParaBlock,
  ParaBlock,
  PrayerItem,
  TableCellData,
} from "./draft-types";

/* -------------------------------------------------------------------------- */
/* ids and text                                                                */
/* -------------------------------------------------------------------------- */

export function newId(prefix = "b"): string {
  const bytes = new Uint8Array(5);
  if (typeof crypto !== "undefined" && crypto.getRandomValues) crypto.getRandomValues(bytes);
  else for (let i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256);
  return `${prefix}_${Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("")}`;
}

export function runsText(runs: DocRun[] | undefined): string {
  return (runs ?? []).map((r) => r.text).join("");
}

/** New runs for an edited text: keeps the first run's formatting and every citation already attached. */
export function runsWithText(runs: DocRun[] | undefined, text: string): DocRun[] {
  if (!text) return [];
  const ids: string[] = [];
  for (const r of runs ?? []) for (const s of r.source_ids ?? []) if (!ids.includes(s)) ids.push(s);
  const first = runs?.[0];
  return [{ text, source_ids: ids, ...(first?.bold != null ? { bold: first.bold } : {}), ...(first?.italic != null ? { italic: first.italic } : {}), ...(first?.underline != null ? { underline: first.underline } : {}) }];
}

/* -------------------------------------------------------------------------- */
/* text containers: the things the cursor can be in                            */
/* -------------------------------------------------------------------------- */

export type TextBlock = HeadingBlock | NumberedParaBlock | ParaBlock | Extract<DocBlock, { type: "verification" }>;

export function isTextBlock(b: DocBlock): b is TextBlock {
  return b.type === "heading" || b.type === "numbered_para" || b.type === "para" || b.type === "verification";
}

export interface ContainerRef {
  id: string;
  blockId: string;
  text: string;
}

export function listContainers(ir: DocIR): ContainerRef[] {
  const out: ContainerRef[] = [];
  for (const b of ir.blocks) {
    if (isTextBlock(b)) out.push({ id: b.id, blockId: b.id, text: runsText(b.runs) });
    else if (b.type === "prayer_list") for (const it of b.items) out.push({ id: it.id, blockId: b.id, text: runsText(it.runs) });
    else if (b.type === "annexure_list") for (const it of b.items) out.push({ id: it.id, blockId: b.id, text: runsText(it.runs) });
    else if (b.type === "table") for (const row of b.rows) for (const c of row) out.push({ id: c.id, blockId: b.id, text: runsText(c.runs) });
  }
  return out;
}

export function containerText(ir: DocIR, id: string): string | null {
  const c = listContainers(ir).find((x) => x.id === id);
  return c ? c.text : null;
}

/** The block that owns a container id (the block itself, or its prayer item / annexure row / table cell). */
export function ownerBlock(ir: DocIR, id: string): DocBlock | undefined {
  return ir.blocks.find((b) => {
    if (b.id === id) return true;
    if (b.type === "prayer_list" || b.type === "annexure_list") return (b.items as { id: string }[]).some((i) => i.id === id);
    if (b.type === "table") return b.rows.some((r) => r.some((c) => c.id === id));
    return false;
  });
}

/** Immutable: returns a new IR with one container's text replaced. Editing a composed block makes it the advocate's own. */
export function setContainerText(ir: DocIR, id: string, text: string): DocIR {
  let changed = false;
  const blocks = ir.blocks.map((b): DocBlock => {
    if (isTextBlock(b) && b.id === id) {
      changed = true;
      return { ...b, composed: false, runs: runsWithText(b.runs, text) } as DocBlock;
    }
    if (b.type === "prayer_list" && b.items.some((i) => i.id === id)) {
      changed = true;
      return { ...b, composed: false, items: b.items.map((i) => (i.id === id ? { ...i, runs: runsWithText(i.runs, text) } : i)) };
    }
    if (b.type === "annexure_list" && b.items.some((i) => i.id === id)) {
      changed = true;
      return { ...b, composed: false, items: b.items.map((i) => (i.id === id ? { ...i, runs: runsWithText(i.runs, text) } : i)) };
    }
    if (b.type === "table" && b.rows.some((r) => r.some((c) => c.id === id))) {
      changed = true;
      return { ...b, composed: false, rows: b.rows.map((r) => r.map((c) => (c.id === id ? { ...c, runs: runsWithText(c.runs, text) } : c))) };
    }
    return b;
  });
  return changed ? { ...ir, blocks } : ir;
}

/* -------------------------------------------------------------------------- */
/* structure edits                                                             */
/* -------------------------------------------------------------------------- */

export function renumber(ir: DocIR): DocIR {
  let n = 0;
  let changed = false;
  const blocks = ir.blocks.map((b) => {
    if (b.type !== "numbered_para") return b;
    n += 1;
    if (b.number === n) return b;
    changed = true;
    return { ...b, number: n };
  });
  return changed ? { ...ir, blocks } : ir;
}

export function replaceBlock(ir: DocIR, block: DocBlock): DocIR {
  return renumber({ ...ir, blocks: ir.blocks.map((b) => (b.id === block.id ? block : b)) });
}

export function insertBlockAfter(ir: DocIR, afterId: string | null, block: DocBlock): DocIR {
  const idx = afterId ? ir.blocks.findIndex((b) => b.id === afterId) : -1;
  const blocks = [...ir.blocks];
  blocks.splice(idx < 0 ? blocks.length : idx + 1, 0, block);
  return renumber({ ...ir, blocks });
}

export function deleteBlock(ir: DocIR, id: string): DocIR {
  if (ir.blocks.length <= 1) return ir;
  return renumber({ ...ir, blocks: ir.blocks.filter((b) => b.id !== id) });
}

export function moveBlock(ir: DocIR, id: string, dir: -1 | 1): DocIR {
  const i = ir.blocks.findIndex((b) => b.id === id);
  const j = i + dir;
  if (i < 0 || j < 0 || j >= ir.blocks.length) return ir;
  const blocks = [...ir.blocks];
  [blocks[i], blocks[j]] = [blocks[j], blocks[i]];
  return renumber({ ...ir, blocks });
}

export function newNumberedPara(text = ""): NumberedParaBlock {
  return { id: newId(), type: "numbered_para", composed: false, number: 0, runs: text ? [{ text, source_ids: [] }] : [] };
}

export function newPara(text = ""): ParaBlock {
  return { id: newId(), type: "para", composed: false, style: "normal", indent: false, runs: text ? [{ text, source_ids: [] }] : [] };
}

export function nextPrayerLabel(items: PrayerItem[]): string {
  const letter = String.fromCharCode("a".charCodeAt(0) + items.length);
  return `(${letter})`;
}

export function newPrayerItem(items: PrayerItem[]): PrayerItem {
  return { id: newId("i"), label: nextPrayerLabel(items), runs: [] };
}

export function newAnnexureItem(items: AnnexureItem[]): AnnexureItem {
  return { id: newId("i"), label: `Annexure ${String.fromCharCode("A".charCodeAt(0) + items.length)}`, runs: [] };
}

/** Relabel prayer items (a), (b), (c)… after an insert or delete. */
export function relabelPrayer(items: PrayerItem[]): PrayerItem[] {
  return items.map((it, i) => ({ ...it, label: `(${String.fromCharCode("a".charCodeAt(0) + i)})` }));
}

/** Containers an instruction can rewrite as a whole: written text, not system-composed boilerplate. */
export function revisableContainers(ir: DocIR): ContainerRef[] {
  const out: ContainerRef[] = [];
  for (const b of ir.blocks) {
    if (b.type === "numbered_para" || (b.type === "para" && !b.composed) || (b.type === "heading" && !b.composed)) {
      const t = runsText(b.runs);
      if (t.trim()) out.push({ id: b.id, blockId: b.id, text: t });
    } else if (b.type === "prayer_list") {
      for (const it of b.items) {
        const t = runsText(it.runs);
        if (t.trim()) out.push({ id: it.id, blockId: b.id, text: t });
      }
    }
  }
  return out;
}

/** Plain-language name for a block, used in lists ("Paragraph 3", "Prayer (b)", "Verification"). */
export function blockLabel(ir: DocIR, containerOrBlockId: string): string {
  const b = ownerBlock(ir, containerOrBlockId);
  if (!b) return "Document";
  switch (b.type) {
    case "numbered_para":
      return `Paragraph ${b.number}`;
    case "prayer_list": {
      const it = b.items.find((i) => i.id === containerOrBlockId);
      return it ? `Prayer ${it.label}` : "Prayer";
    }
    case "heading":
      return "Heading";
    case "verification":
      return "Verification";
    case "signature":
      return "Signature block";
    case "court_header":
      return "Court heading";
    case "cause_title":
      return "Parties";
    case "annexure_list":
      return "Annexures";
    case "table":
      return "Table";
    case "para":
      return "Paragraph";
    default:
      return "Document";
  }
}

/**
 * Apply one suggested change from "Revise the document" to the working copy.
 * Returns null when the text has moved on since the suggestion was made, so nothing is overwritten by mistake.
 */
export function applyReviseChange(
  ir: DocIR,
  c: { container_id: string; start: number; end: number; original: string; proposed: string },
): DocIR | null {
  const text = containerText(ir, c.container_id);
  if (text === null) return null;
  if (c.start === 0 && c.end === c.original.length && text === c.original) return setContainerText(ir, c.container_id, c.proposed);
  if (text.slice(c.start, c.end) === c.original) return setContainerText(ir, c.container_id, text.slice(0, c.start) + c.proposed + text.slice(c.end));
  const first = text.indexOf(c.original);
  if (first >= 0 && text.indexOf(c.original, first + 1) < 0) return setContainerText(ir, c.container_id, text.slice(0, first) + c.proposed + text.slice(first + c.original.length));
  return null;
}

/* -------------------------------------------------------------------------- */
/* marks: highlights inside a piece of text                                    */
/* -------------------------------------------------------------------------- */

export interface TextMark {
  start: number;
  end: number;
  kind: "fill" | "check";
  message?: string;
  findingId?: string;
}

const FILL_RE = /\[(?=[^\]\n]{2,90}\])(?![\d\s.,;:/\-]+\])[^[\]\n]+\]|_{3,}/g;

/** Placeholders and open blanks (always), plus review findings that point at a range. Non-overlapping, sorted. */
export function computeMarks(text: string, findings: DocFinding[] = []): TextMark[] {
  const marks: TextMark[] = [];
  for (const m of Array.from(text.matchAll(FILL_RE))) marks.push({ start: m.index ?? 0, end: (m.index ?? 0) + m[0].length, kind: "fill", message: "To fill in before filing" });
  for (const f of findings) {
    if (f.severity === "review" && f.start != null && f.end != null && f.end > f.start && f.end <= text.length) {
      marks.push({ start: f.start, end: f.end, kind: "check", message: f.message, findingId: f.id });
    }
  }
  marks.sort((a, b) => a.start - b.start || (a.kind === "fill" ? -1 : 1));
  const out: TextMark[] = [];
  let edge = 0;
  for (const m of marks) {
    if (m.start < edge) continue;
    out.push(m);
    edge = m.end;
  }
  return out;
}

/* -------------------------------------------------------------------------- */
/* misc                                                                        */
/* -------------------------------------------------------------------------- */

export function cloneIR(ir: DocIR): DocIR {
  return typeof structuredClone === "function" ? structuredClone(ir) : (JSON.parse(JSON.stringify(ir)) as DocIR);
}

export function isEmptyCell(c: TableCellData) {
  return !runsText(c.runs).trim();
}

/** Short labels used on the printed page for Place / Date, per language. */
export const PLACE_DATE: Record<string, { place: string; date: string }> = {
  en: { place: "Place", date: "Date" },
  hi: { place: "स्थान", date: "दिनांक" },
  mr: { place: "ठिकाण", date: "दिनांक" },
  te: { place: "స్థలం", date: "తేదీ" },
  ta: { place: "இடம்", date: "தேதி" },
  kn: { place: "ಸ್ಥಳ", date: "ದಿನಾಂಕ" },
  ml: { place: "സ്ഥലം", date: "തീയതി" },
  gu: { place: "સ્થળ", date: "તારીખ" },
  bn: { place: "স্থান", date: "তারিখ" },
  pa: { place: "ਸਥਾਨ", date: "ਮਿਤੀ" },
  od: { place: "ସ୍ଥାନ", date: "ତାରିଖ" },
  ur: { place: "مقام", date: "تاریخ" },
  as: { place: "স্থান", date: "তাৰিখ" },
  ne: { place: "स्थान", date: "मिति" },
  kok: { place: "सुवात", date: "तारीख" },
  mai: { place: "स्थान", date: "तिथि" },
  doi: { place: "थाहर", date: "तरीक" },
  sa: { place: "स्थानम्", date: "दिनाङ्कः" },
  sd: { place: "هنڌ", date: "تاريخ" },
  ks: { place: "جاے", date: "تاریخ" },
};

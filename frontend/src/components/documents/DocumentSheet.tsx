"use client";

import * as React from "react";
import {
  ArrowDown,
  ArrowUp,
  BookMarked,
  ExternalLink,
  FileText,
  FilePlus2,
  Heading as HeadingIcon,
  ListPlus,
  MoreHorizontal,
  Pencil,
  Scissors,
  Trash2,
} from "lucide-react";
import { languageTag } from "@/lib/languages";
import { cn } from "@/lib/utils";
import {
  Badge,
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Popover,
  PopoverContent,
  PopoverTrigger,
  Tooltip,
} from "@/components/ui";
import type { EditSource, SuggestionFetcher } from "@/components/editor";
import { EditableText, type TextSelectionRange } from "./EditableText";
import { hasDetailsForm } from "./BlockForms";
import { PLACE_DATE, ownerBlock, runsText } from "./ir-utils";
import type {
  AnnexureListBlock,
  CauseTitleBlock,
  DocBlock,
  DocFinding,
  DocIR,
  DocParty,
  DocRun,
  DocSource,
  HeadingBlock,
  PageCss,
  ParaBlock,
  PrayerListBlock,
  SignatureBlock,
  TableBlock,
} from "./draft-types";
import "./sheet.css";

export type AddKind = "numbered_para" | "para" | "heading" | "page_break";

export interface SheetHandlers {
  onActivate: (id: string, sel?: TextSelectionRange) => void;
  onText: (id: string, text: string) => void;
  onEditSource: (source: EditSource, note?: string) => void;
  onSplit: (id: string, offset: number) => void;
  onBackspaceEmpty: (id: string) => void;
  onEditDetails: (blockId: string) => void;
  onAddAfter: (blockId: string, kind: AddKind) => void;
  onMove: (blockId: string, dir: -1 | 1) => void;
  onRemove: (blockId: string) => void;
  onAddItem: (blockId: string, afterItemId?: string) => void;
  onRemoveItem: (blockId: string, itemId: string) => void;
  /** Open an uploaded file that a paragraph relies on. */
  onOpenSource?: (documentId: string) => void;
  fetchSuggestion: (containerId: string) => SuggestionFetcher;
}

const INDENT_KINDS = new Set(["intro", "vakalatnama_body", "vakalatnama_ratify", "vakalatnama_witness"]);

/** Citation ids used by the text inside a block. */
function sourceIdsOf(b: DocBlock): string[] {
  const ids: string[] = [];
  const add = (runs?: DocRun[]) => {
    for (const r of runs ?? []) for (const s of r.source_ids ?? []) if (!ids.includes(s)) ids.push(s);
  };
  if ("runs" in b) add(b.runs);
  if (b.type === "prayer_list" || b.type === "annexure_list") for (const it of b.items) add(it.runs);
  if (b.type === "table") for (const r of b.rows) for (const c of r) add(c.runs);
  return ids;
}

/* -------------------------------------------------------------------------- */

function SourcesButton({ ids, sources, onOpen }: { ids: string[]; sources: Record<string, DocSource>; onOpen?: (documentId: string) => void }) {
  const list = ids.map((id) => ({ id, s: sources[id] })).filter((x) => !!x.s);
  if (!list.length) return null;
  const unverified = list.some((x) => !x.s.verified);
  return (
    <Popover>
      <Tooltip content={`${list.length} ${list.length === 1 ? "source" : "sources"} from the case record`}>
        <PopoverTrigger asChild>
          <Button variant="ghost" size="icon-xs" aria-label={`Sources for this paragraph (${list.length})`} className={cn("bg-surface shadow-xs", unverified && "text-warning")}>
            <BookMarked />
          </Button>
        </PopoverTrigger>
      </Tooltip>
      <PopoverContent align="end" side="bottom" className="w-[min(360px,calc(100vw-24px))] p-0">
        <div className="border-b border-border px-3 py-2">
          <p className="text-sm font-semibold text-fg">Where this comes from</p>
          <p className="text-2xs text-fg-subtle">Taken from the case record. Check each one before you file.</p>
        </div>
        <ul className="scroll-thin max-h-72 divide-y divide-border overflow-y-auto">
          {list.map(({ id, s }) => (
            <li key={id} className="space-y-1 px-3 py-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold text-fg">{s.label}</span>
                <Badge tone={s.verified ? "success" : "warning"} size="sm">
                  {s.verified ? "Checked" : "Not checked yet"}
                </Badge>
              </div>
              {s.text && s.text !== s.label && <p className="text-xs leading-5 text-fg-muted">{s.text}</p>}
              {onOpen && id.startsWith("d:") && (
                <button type="button" onClick={() => onOpen(id.slice(2))} className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline">
                  Open the file <ExternalLink className="size-3" />
                </button>
              )}
            </li>
          ))}
        </ul>
      </PopoverContent>
    </Popover>
  );
}

function BlockMenu({ block, readOnly, index, count, h }: { block: DocBlock; readOnly: boolean; index: number; count: number; h: SheetHandlers }) {
  const [open, setOpen] = React.useState(false);
  if (readOnly) return null;
  return (
    <DropdownMenu open={open} onOpenChange={setOpen}>
      <Tooltip content="Change this part">
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="icon-xs" aria-label="Options for this part of the document" className="bg-surface shadow-xs">
            <MoreHorizontal />
          </Button>
        </DropdownMenuTrigger>
      </Tooltip>
      <DropdownMenuContent align="end" className="w-56">
        {hasDetailsForm(block) && (
          <DropdownMenuItem onSelect={() => h.onEditDetails(block.id)}>
            <Pencil />
            {block.type === "para" || block.type === "heading" ? "Style…" : "Edit details…"}
          </DropdownMenuItem>
        )}
        {block.type === "prayer_list" && (
          <DropdownMenuItem onSelect={() => h.onAddItem(block.id)}>
            <ListPlus />
            Add a relief
          </DropdownMenuItem>
        )}
        {block.type === "annexure_list" && (
          <DropdownMenuItem onSelect={() => h.onAddItem(block.id)}>
            <ListPlus />
            Add an annexure
          </DropdownMenuItem>
        )}
        <DropdownMenuItem onSelect={() => h.onAddAfter(block.id, "numbered_para")}>
          <FilePlus2 />
          Add a numbered paragraph below
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => h.onAddAfter(block.id, "para")}>
          <FilePlus2 />
          Add a plain paragraph below
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => h.onAddAfter(block.id, "heading")}>
          <HeadingIcon />
          Add a heading below
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => h.onAddAfter(block.id, "page_break")}>
          <Scissors />
          Start a new page below
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem disabled={index <= 0} onSelect={() => h.onMove(block.id, -1)}>
          <ArrowUp />
          Move up
        </DropdownMenuItem>
        <DropdownMenuItem disabled={index >= count - 1} onSelect={() => h.onMove(block.id, 1)}>
          <ArrowDown />
          Move down
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem tone="danger" disabled={count <= 1} onSelect={() => h.onRemove(block.id)}>
          <Trash2 />
          Delete this part
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/* -------------------------------------------------------------------------- */

export interface DocumentSheetProps {
  ir: DocIR;
  page: PageCss;
  caseId: string;
  readOnly: boolean;
  activeId: string | null;
  initialSelection: TextSelectionRange | null;
  findings: DocFinding[];
  sources: Record<string, DocSource>;
  flashId?: string | null;
  /** Phone-sized screens: the page flows to the screen instead of keeping A4 proportions. */
  reflow: boolean;
  showGuides?: boolean;
  handlers: SheetHandlers;
  onPagesEstimate?: (pages: number) => void;
}

const PX_PER_MM = 96 / 25.4;

export function DocumentSheet({
  ir,
  page,
  caseId,
  readOnly,
  activeId,
  initialSelection,
  findings,
  sources,
  flashId,
  reflow,
  showGuides = true,
  handlers: h,
  onPagesEstimate,
}: DocumentSheetProps) {
  const sheetRef = React.useRef<HTMLDivElement | null>(null);
  const [heightMm, setHeightMm] = React.useState(page.height_mm);
  const activeBlockId = activeId ? ownerBlock(ir, activeId)?.id ?? null : null;

  React.useEffect(() => {
    const el = sheetRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => setHeightMm(el.getBoundingClientRect().height / PX_PER_MM));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const contentH = page.content_height_mm || page.height_mm - page.margins_mm.top - page.margins_mm.bottom;
  const pageCount = Math.max(1, Math.ceil((heightMm - page.margins_mm.top - page.margins_mm.bottom) / contentH - 0.02));
  React.useEffect(() => {
    onPagesEstimate?.(pageCount);
  }, [pageCount, onPagesEstimate]);

  const byContainer = React.useMemo(() => {
    const m = new Map<string, DocFinding[]>();
    for (const f of findings) {
      const k = f.container_id || f.block_id;
      if (!k) continue;
      m.set(k, [...(m.get(k) ?? []), f]);
    }
    return m;
  }, [findings]);

  const lang = ir.language || "en";
  const pd = PLACE_DATE[lang] ?? PLACE_DATE.en;

  const style = {
    width: `${page.width_mm}mm`,
    minHeight: `${page.height_mm}mm`,
    padding: `${page.margins_mm.top}mm ${page.margins_mm.right}mm ${page.margins_mm.bottom}mm ${page.margins_mm.left}mm`,
    "--doc-font": page.font_stack,
    "--doc-fs": `${page.font_size_pt}pt`,
    "--doc-lh": String(page.line_height),
    "--doc-gap": `${page.paragraph_spacing_pt}pt`,
    "--doc-align": page.text_align,
    "--doc-hang": `${page.numbered_para_hanging_indent_mm}mm`,
    "--doc-mr": `${page.margins_mm.right}mm`,
  } as React.CSSProperties;

  /** One editable piece of text (a function, not a component, so editors are never remounted by a re-render). */
  const txt = ({ id, text, className, placeholder, split = true, label }: { id: string; text: string; className?: string; placeholder?: string; split?: boolean; label?: string }) => (
    <EditableText
      id={id}
      text={text}
      language={lang}
      readOnly={readOnly}
      active={activeId === id}
      initialSelection={activeId === id ? initialSelection : null}
      findings={byContainer.get(id)}
      caseId={caseId}
      placeholder={placeholder}
      fetchSuggestion={h.fetchSuggestion(id)}
      onActivate={h.onActivate}
      onChange={(t) => h.onText(id, t)}
      onEditSource={h.onEditSource}
      onSplit={split ? (o) => h.onSplit(id, o) : undefined}
      onBackspaceEmpty={() => h.onBackspaceEmpty(id)}
      className={className}
      ariaLabel={label}
    />
  );

  const clickable = (blockId: string, extra?: string) =>
    readOnly
      ? { className: extra }
      : {
          className: cn("doc-click", extra),
          role: "button" as const,
          tabIndex: 0,
          title: "Click to change",
          onClick: () => h.onEditDetails(blockId),
          onKeyDown: (e: React.KeyboardEvent) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              h.onEditDetails(blockId);
            }
          },
        };

  const parties = (list: DocParty[]) => (
    <div className="grid" style={{ gridTemplateColumns: "74% 26%", marginBottom: "2pt" }}>
      {list.map((p, i) => (
        <React.Fragment key={i}>
          <div className="text-left" style={{ lineHeight: 1.15, marginBottom: "2pt" }}>
            <b>
              {list.length > 1 ? `${i + 1}.  ` : ""}
              {p.name}
            </b>
            {p.detail ? `, ${p.detail}` : ""}
          </div>
          <div className="text-right font-bold" style={{ lineHeight: 1.15, marginBottom: "2pt" }}>
            {p.role ? `... ${p.role}` : ""}
          </div>
        </React.Fragment>
      ))}
    </div>
  );

  const renderBlock = (b: DocBlock): React.ReactNode => {
    switch (b.type) {
      case "court_header":
        return (
          <div {...clickable(b.id, "text-center font-bold")} style={{ lineHeight: 1.15 }}>
            {b.lines.map((l, i) => (
              <div key={i} style={{ marginBottom: "4pt" }}>
                {l}
              </div>
            ))}
            {b.subtitle ? <div style={{ marginBottom: "4pt" }}>{b.subtitle}</div> : null}
          </div>
        );
      case "cause_title": {
        const c = b as CauseTitleBlock;
        return (
          <div {...clickable(b.id)}>
            {c.case_line ? (
              <div className="text-center font-bold" style={{ lineHeight: 1.15, margin: "8pt 0" }}>
                {c.case_line}
              </div>
            ) : null}
            {parties(c.left)}
            <div className="text-center font-bold" style={{ lineHeight: 1.15, margin: "4pt 0" }}>
              {c.versus}
            </div>
            {parties(c.right)}
            {c.matter_line ? (
              <div className="italic" style={{ lineHeight: 1.15, margin: "6pt 0" }}>
                {c.matter_line}
              </div>
            ) : null}
          </div>
        );
      }
      case "heading": {
        const hb = b as HeadingBlock;
        return (
          <div
            className="font-bold"
            style={{
              textAlign: hb.align,
              textDecoration: hb.underline ? "underline" : undefined,
              fontSize: hb.level === 1 ? "calc(var(--doc-fs) + 1pt)" : undefined,
              marginTop: hb.level === 1 ? "8pt" : "6pt",
              lineHeight: 1.15,
            }}
          >
            {txt({ id: b.id, text: runsText(hb.runs), split: false, label: "Heading", placeholder: "Heading" })}
          </div>
        );
      }
      case "numbered_para":
        return (
          <div className="doc-num">
            <span className="doc-num-label">{b.number}.</span>
            {txt({ id: b.id, text: runsText(b.runs), label: `Paragraph ${b.number}`, placeholder: "Type or dictate this paragraph…" })}
          </div>
        );
      case "para": {
        const pb = b as ParaBlock;
        const align = pb.align || page.text_align;
        const firstLine = pb.indent || (INDENT_KINDS.has(pb.kind || "") && (align === "justify" || align === "left"));
        return (
          <div
            style={{
              textAlign: align,
              textIndent: pb.style === "quote" ? undefined : firstLine ? "var(--doc-hang)" : undefined,
              marginLeft: pb.style === "quote" ? "12.7mm" : undefined,
              fontStyle: pb.style === "normal" ? undefined : "italic",
            }}
          >
            {txt({ id: b.id, text: runsText(pb.runs), label: "Paragraph", placeholder: "Type or dictate here…" })}
          </div>
        );
      }
      case "prayer_list": {
        const pl = b as PrayerListBlock;
        return (
          <div>
            {pl.heading ? (
              <div className="text-center font-bold underline" style={{ margin: "10pt 0 6pt", lineHeight: 1.15 }}>
                {pl.heading}
              </div>
            ) : null}
            {pl.intro ? (
              <div {...clickable(b.id)} style={{ textIndent: "var(--doc-hang)", marginBottom: "var(--doc-gap)" }}>
                {pl.intro}
              </div>
            ) : null}
            {pl.items.map((it) => (
              <div key={it.id} className="doc-item doc-num" style={{ marginLeft: "var(--doc-hang)", marginBottom: "var(--doc-gap)" }}>
                <span className="doc-num-label">{it.label}</span>
                {txt({ id: it.id, text: runsText(it.runs), label: `Prayer ${it.label}`, placeholder: "Type or dictate this relief…" })}
                {!readOnly && pl.items.length > 1 && (
                  <Tooltip content="Remove this relief">
                    <Button variant="ghost" size="icon-xs" className="doc-item-remove bg-surface text-fg-subtle shadow-xs" aria-label={`Remove prayer ${it.label}`} onClick={() => h.onRemoveItem(b.id, it.id)}>
                      <Trash2 />
                    </Button>
                  </Tooltip>
                )}
              </div>
            ))}
          </div>
        );
      }
      case "verification":
        return (
          <div>
            <div {...clickable(b.id, "text-center font-bold underline")} style={{ margin: "12pt 0 6pt", lineHeight: 1.15 }}>
              {b.heading}
            </div>
            <div style={{ textIndent: "var(--doc-hang)" }}>
              {txt({ id: b.id, text: runsText(b.runs), label: "Verification", placeholder: "Verification text", split: false })}
            </div>
          </div>
        );
      case "signature": {
        const sb = b as SignatureBlock;
        return (
          <div {...clickable(b.id)}>
            <div className="grid grid-cols-2" style={{ lineHeight: 1.15 }}>
              <div style={{ paddingTop: "18pt" }}>
                <div>
                  {pd.place}: {sb.place || "____________"}
                </div>
                <div>
                  {pd.date}: {sb.date || "____________"}
                </div>
              </div>
              <div className="text-right">
                {sb.signatories.map((s, i) => (
                  <div key={i} style={{ paddingTop: "26pt" }}>
                    <div>______________________</div>
                    {s.label ? <div className="font-bold">{s.label}</div> : null}
                    {s.name ? <div>{s.name}</div> : null}
                    {s.detail ? <div>{s.detail}</div> : null}
                  </div>
                ))}
              </div>
            </div>
            {sb.attestation.map((l, i) => {
              const last = i === sb.attestation.length - 1 && sb.attestation.length > 1;
              return (
                <div key={i} className={cn(last ? "text-right font-bold" : "text-left italic")} style={{ marginTop: i === 0 ? "14pt" : "6pt", lineHeight: 1.15 }}>
                  {l}
                </div>
              );
            })}
          </div>
        );
      }
      case "annexure_list": {
        const al = b as AnnexureListBlock;
        return (
          <div>
            <div {...clickable(b.id, "text-center font-bold underline")} style={{ margin: "14pt 0 6pt", lineHeight: 1.15 }}>
              {al.heading}
            </div>
            <table className="doc-table" data-borders="true">
              <colgroup>
                <col style={{ width: "28%" }} />
                <col style={{ width: "72%" }} />
              </colgroup>
              <tbody>
                {al.items.map((it) => (
                  <tr key={it.id}>
                    <td className="font-bold" style={{ textAlign: "left" }}>
                      {it.label}
                    </td>
                    <td style={{ textAlign: "left" }}>
                      {txt({ id: it.id, text: runsText(it.runs), split: false, label: it.label, placeholder: "Describe this document" })}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
      }
      case "table": {
        const tb = b as TableBlock;
        const ncols = Math.max(1, ...tb.rows.map((r) => r.length));
        const pct = tb.col_widths_pct.length === ncols ? tb.col_widths_pct : Array.from({ length: ncols }, () => 100 / ncols);
        const sum = pct.reduce((a, c) => a + c, 0) || 100;
        return (
          <table className="doc-table" data-borders={tb.borders ? "true" : "false"}>
            <colgroup>
              {pct.map((p, i) => (
                <col key={i} style={{ width: `${(p / sum) * 100}%` }} />
              ))}
            </colgroup>
            <tbody>
              {tb.rows.map((row, ri) => (
                <tr key={ri} data-header={ri < tb.header_rows ? "true" : "false"}>
                  {row.map((c) => (
                    <td key={c.id} style={{ textAlign: "left", fontWeight: ri < tb.header_rows || c.bold ? 700 : undefined }}>
                      {txt({ id: c.id, text: runsText(c.runs), split: false, label: "Table cell", placeholder: "" })}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        );
      }
      case "page_break":
        return <div className="doc-break">New page</div>;
      default:
        return null;
    }
  };

  const guides: React.ReactNode[] = [];
  if (showGuides && !reflow)
    for (let n = 1; n < pageCount; n++) {
      guides.push(
        <div key={n} className="doc-page-guide" style={{ top: `${page.margins_mm.top + n * contentH}mm` }} aria-hidden>
          <span title={`About where page ${n + 1} starts when printed`}>Page {n + 1}</span>
        </div>,
      );
    }

  return (
    <div
      ref={sheetRef}
      className="doc-sheet"
      data-reflow={reflow ? "true" : undefined}
      style={style}
      lang={languageTag(lang)}
      role="document"
      aria-label={ir.title || "Document"}
    >
      {guides}
      {ir.blocks.map((b, i) => {
        const sIds = sourceIdsOf(b);
        const editable = !readOnly && b.type !== "page_break" ? true : !readOnly;
        return (
          <div
            key={b.id}
            id={`blk-${b.id}`}
            className="doc-block"
            data-block-id={b.id}
            data-editable={editable ? "true" : undefined}
            data-active={activeBlockId === b.id ? "true" : undefined}
            data-flash={flashId === b.id ? "true" : undefined}
          >
            {renderBlock(b)}
            {(sIds.length > 0 || !readOnly || (b.composed && b.type !== "page_break")) && (
              <div className="doc-tools" data-sticky={sIds.length > 0 && sIds.some((id) => sources[id] && !sources[id].verified) ? "true" : undefined}>
                {b.composed && b.type !== "page_break" && (
                  <Tooltip content={readOnly ? "Written from the case record" : "Written from the case record. Editing it makes it your own text."}>
                    <span className="doc-composed" tabIndex={0} aria-label="From the case record">
                      <FileText />
                    </span>
                  </Tooltip>
                )}
                <SourcesButton ids={sIds} sources={sources} onOpen={h.onOpenSource} />
                <BlockMenu block={b} readOnly={readOnly} index={i} count={ir.blocks.length} h={h} />
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

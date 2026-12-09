import { FileImage, FileSpreadsheet, FileText, FileType2, type LucideIcon } from "lucide-react";
import type { DocumentItem } from "@/lib/types";

/** What a stored file is, in the words an advocate uses. */
export type FileKind = "pdf" | "word" | "image" | "text";

export const MAX_UPLOAD_MB = 25;
export const MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024;

/** Extensions the case file accepts (the server decides by extension and checks the content). */
export const ACCEPTED_EXTENSIONS = [".pdf", ".docx", ".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".txt", ".md", ".csv"];
export const ACCEPT_ATTR = ACCEPTED_EXTENSIONS.join(",");

const EXT_KIND: Record<string, FileKind> = {
  pdf: "pdf",
  docx: "word",
  png: "image",
  jpg: "image",
  jpeg: "image",
  webp: "image",
  tif: "image",
  tiff: "image",
  txt: "text",
  md: "text",
  csv: "text",
};

export function extensionOf(name: string): string {
  const i = name.lastIndexOf(".");
  return i < 0 ? "" : name.slice(i + 1).toLowerCase();
}

export function fileKindOf(name: string, mime?: string | null): FileKind {
  const ext = extensionOf(name);
  if (EXT_KIND[ext]) return EXT_KIND[ext];
  const m = (mime || "").toLowerCase();
  if (m.includes("pdf")) return "pdf";
  if (m.includes("wordprocessingml")) return "word";
  if (m.startsWith("image/")) return "image";
  return "text";
}

/**
 * How the viewer shows a stored file. The server shows Word and TIFF files as PDF pages,
 * so those open like a PDF; pictures open as pictures; the rest as plain text.
 */
export function viewKindOf(name: string, mime?: string | null): "pdf" | "image" | "text" {
  const ext = extensionOf(name);
  if (ext === "tif" || ext === "tiff") return "pdf";
  const k = fileKindOf(name, mime);
  return k === "word" ? "pdf" : k;
}

export const KIND_META: Record<FileKind, { label: string; plural: string; icon: LucideIcon; tint: string }> = {
  pdf: { label: "PDF", plural: "PDFs", icon: FileText, tint: "bg-danger-soft text-danger" },
  word: { label: "Word", plural: "Word files", icon: FileType2, tint: "bg-info-soft text-info" },
  image: { label: "Image", plural: "Images", icon: FileImage, tint: "bg-violet-soft text-violet" },
  text: { label: "Text", plural: "Text files", icon: FileSpreadsheet, tint: "bg-surface-sunken text-fg-muted" },
};

/** The mime type to give a Blob so the browser renders it. */
export function mimeForKind(name: string, kind: FileKind): string {
  const ext = extensionOf(name);
  if (kind === "pdf") return "application/pdf";
  if (kind === "image") return ext === "jpg" || ext === "jpeg" ? "image/jpeg" : ext === "tif" || ext === "tiff" ? "image/tiff" : `image/${ext || "png"}`;
  if (kind === "word") return "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
  return "text/plain";
}

/** Plain-words reason a file can't be uploaded, or null when it's fine. */
export function validateUpload(file: File): string | null {
  const ext = extensionOf(file.name);
  if (ext === "doc") return `“${file.name}” is an old Word format. Save it as .docx or PDF and upload it again.`;
  if (!ext || !EXT_KIND[ext]) return `“${file.name}” can't be uploaded. Use a PDF, Word (.docx), image or text file.`;
  if (file.size === 0) return `“${file.name}” is empty.`;
  if (file.size > MAX_UPLOAD_BYTES) return `“${file.name}” is ${(file.size / (1024 * 1024)).toFixed(0)} MB. The limit is ${MAX_UPLOAD_MB} MB per file.`;
  return null;
}

/** How well the text of a stored file was read, in lawyer language. null = nothing worth showing. */
export function readingStatus(d: Pick<DocumentItem, "ocr_status" | "chunks_count">):
  | { label: string; tone: "success" | "info" | "warning" | "neutral" }
  | null {
  if (d.ocr_status === "placeholder") return { label: "Text not readable", tone: "warning" };
  if (d.ocr_status === "ocr") return { label: "Read from scan", tone: "info" };
  if (d.chunks_count > 0) return { label: "Searchable", tone: "success" };
  return { label: "Not searchable", tone: "neutral" };
}

/** A paralegal may remove only their own file within 24 hours; advocates may remove any. */
export function canDeleteDocument(
  doc: Pick<DocumentItem, "uploaded_by" | "created_at">,
  user: { id: string; role: string } | null | undefined,
  /** Whether this person's role may delete any document (Team & roles). Defaults to advocates. */
  canDeleteAny?: boolean,
): boolean {
  if (!user) return false;
  if (canDeleteAny ?? (user.role === "senior_advocate" || user.role === "junior_advocate")) return true;
  if (!doc.uploaded_by || doc.uploaded_by !== user.id || !doc.created_at) return false;
  return Date.now() - new Date(doc.created_at).getTime() < 24 * 60 * 60 * 1000;
}

/** Page count of a PDF without a PDF library: counts page objects, falls back to /Count. */
export function countPdfPages(bytes: ArrayBuffer): number | null {
  try {
    const text = new TextDecoder("latin1").decode(new Uint8Array(bytes));
    const pages = text.match(/\/Type\s*\/Page(?![A-Za-z])/g);
    if (pages && pages.length > 0) return pages.length;
    let max = 0;
    for (const m of Array.from(text.matchAll(/\/Count\s+(\d+)/g))) max = Math.max(max, Number(m[1]));
    return max > 0 ? max : null;
  } catch {
    return null;
  }
}

/**
 * Text taken from a PDF breaks at every line of the printed page. For reading in a narrow pane, join the
 * lines of one sentence back together; keep a break after a short line (a heading) or a finished sentence.
 */
export function reflowText(text: string): string {
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  const out: string[] = [];
  for (const raw of lines) {
    const line = raw.trim();
    if (!line) {
      if (out.length && out[out.length - 1] !== "") out.push("");
      continue;
    }
    const prev = out.length ? out[out.length - 1] : "";
    const endsSentence = /[.!?:;।॥)”"'\]]$/.test(prev);
    if (prev && !endsSentence && prev.length >= 40) out[out.length - 1] = `${prev} ${line}`;
    else out.push(line);
  }
  return out.join("\n").replace(/\n{3,}/g, "\n\n");
}

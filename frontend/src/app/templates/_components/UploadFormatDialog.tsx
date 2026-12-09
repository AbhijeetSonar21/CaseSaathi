"use client";

import * as React from "react";
import { FileType2, FileText, Loader2, UploadCloud, X } from "lucide-react";
import { cn, formatBytes } from "@/lib/utils";
import { Button, Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader, Field, Input, Notice, Progress, Select } from "@/components/ui";
import { draftErrorMessage, useDocTypes } from "@/components/documents/draft-api";
import { uploadWithProgress } from "@/components/documents/upload";
import { extensionOf } from "@/components/documents/files";
import type { TemplateFull } from "@/components/documents/template-types";

const MAX_MB = 15;
const AUTO = "__auto";

function check(file: File): string | null {
  const ext = extensionOf(file.name);
  if (ext === "doc") return `“${file.name}” is an old Word format. Save it as .docx or PDF and upload it again.`;
  if (ext !== "docx" && ext !== "pdf") return `“${file.name}” can't be used as a court format. Upload a Word (.docx) or PDF file.`;
  if (file.size === 0) return `“${file.name}” is empty.`;
  if (file.size > MAX_MB * 1024 * 1024) return `“${file.name}” is ${(file.size / (1024 * 1024)).toFixed(0)} MB. A court format can be up to ${MAX_MB} MB.`;
  return null;
}

/** Upload a court format: pick a Word or PDF file, say what it is for, and it is read straight away. */
export function UploadFormatDialog({
  open,
  onOpenChange,
  initialFile,
  onUploaded,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  initialFile?: File | null;
  onUploaded: (t: TemplateFull) => void;
}) {
  const types = useDocTypes();
  const inputRef = React.useRef<HTMLInputElement | null>(null);
  const [file, setFile] = React.useState<File | null>(null);
  const [fileError, setFileError] = React.useState<string | null>(null);
  const [name, setName] = React.useState("");
  const [docType, setDocType] = React.useState(AUTO);
  const [language, setLanguage] = React.useState("en");
  const [pct, setPct] = React.useState(0);
  const [phase, setPhase] = React.useState<"idle" | "sending" | "reading">("idle");
  const [error, setError] = React.useState<string | null>(null);
  const [over, setOver] = React.useState(false);
  const abort = React.useRef<AbortController | null>(null);

  const pick = React.useCallback((f: File | null | undefined) => {
    if (!f) return;
    const problem = check(f);
    setFileError(problem);
    setError(null);
    setFile(problem ? null : f);
  }, []);

  React.useEffect(() => {
    if (!open) return;
    setFile(null);
    setFileError(null);
    setError(null);
    setName("");
    setDocType(AUTO);
    setLanguage("en");
    setPhase("idle");
    setPct(0);
    if (initialFile) pick(initialFile);
  }, [open, initialFile, pick]);

  const busy = phase !== "idle";
  const submit = async () => {
    if (!file || busy) return;
    setError(null);
    setPct(0);
    setPhase("sending");
    const ctrl = new AbortController();
    abort.current = ctrl;
    try {
      const out = await uploadWithProgress<TemplateFull>("/api/templates", file, {
        signal: ctrl.signal,
        fields: { ...(name.trim() ? { name: name.trim() } : {}), ...(docType !== AUTO ? { doc_type: docType } : {}), language },
        onProgress: (p) => {
          setPct(p);
          if (p >= 100) setPhase("reading");
        },
      });
      onOpenChange(false);
      onUploaded(out);
    } catch (err) {
      if (ctrl.signal.aborted) return;
      setError(draftErrorMessage(err, "The upload didn't go through. Please try again."));
    } finally {
      setPhase("idle");
    }
  };

  const Icon = file && extensionOf(file.name) === "pdf" ? FileText : FileType2;

  return (
    <Dialog open={open} onOpenChange={(o) => (busy ? undefined : onOpenChange(o))}>
      <DialogContent size="md" onInteractOutside={(e) => busy && e.preventDefault()} onEscapeKeyDown={(e) => busy && e.preventDefault()}>
        <DialogHeader title="Upload a court format" description="A Word (.docx) or PDF file laid out the way your court expects. It is read as soon as it arrives." icon={<UploadCloud />} />
        <DialogBody className="space-y-4">
          <input
            ref={inputRef}
            type="file"
            accept=".docx,.pdf"
            className="sr-only"
            tabIndex={-1}
            aria-hidden
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              pick(f);
            }}
          />
          {!file ? (
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setOver(true);
              }}
              onDragLeave={() => setOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setOver(false);
                pick(e.dataTransfer.files?.[0]);
              }}
              className={cn(
                "flex flex-col items-center gap-2 rounded-xl border border-dashed px-6 py-9 text-center transition-colors",
                over ? "border-primary bg-primary-soft/60" : "border-border-strong bg-surface-muted/60",
              )}
            >
              <span className="flex size-11 items-center justify-center rounded-xl border border-border bg-surface text-fg-muted shadow-xs">
                <UploadCloud className="size-5" />
              </span>
              <p className="text-sm font-medium text-fg">Drop your court format here</p>
              <p className="text-xs text-fg-subtle">Word (.docx) or PDF, up to {MAX_MB} MB</p>
              <Button variant="secondary" size="sm" onClick={() => inputRef.current?.click()} className="mt-1">
                Choose a file
              </Button>
            </div>
          ) : (
            <div className="flex items-center gap-3 rounded-xl border border-border bg-surface-muted/60 p-3">
              <span className={cn("flex size-10 shrink-0 items-center justify-center rounded-lg", extensionOf(file.name) === "pdf" ? "bg-danger-soft text-danger" : "bg-info-soft text-info")}>
                <Icon className="size-5" />
              </span>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium text-fg">{file.name}</p>
                <p className="text-xs text-fg-subtle">
                  {extensionOf(file.name) === "pdf" ? "PDF" : "Word"} · {formatBytes(file.size)}
                </p>
              </div>
              {!busy && (
                <Button variant="ghost" size="icon-sm" aria-label="Choose a different file" onClick={() => setFile(null)}>
                  <X />
                </Button>
              )}
            </div>
          )}
          {fileError && <Notice tone="danger">{fileError}</Notice>}

          {file && (
            <>
              <Field label="Name" htmlFor="tpl-name" optional hint="Leave empty to use the name we find in the file.">
                <Input id="tpl-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} disabled={busy} placeholder="For example: District Court affidavit" />
              </Field>
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="What it is for" htmlFor="tpl-type">
                  <Select
                    id="tpl-type"
                    value={docType}
                    onValueChange={setDocType}
                    disabled={busy}
                    options={[{ value: AUTO, label: "Work it out from the file" }, ...(types.data?.types ?? []).filter((t) => t.supports_template).map((t) => ({ value: t.key, label: t.label }))]}
                  />
                </Field>
                <Field label="Language" htmlFor="tpl-lang">
                  <Select
                    id="tpl-lang"
                    value={language}
                    onValueChange={setLanguage}
                    disabled={busy}
                    options={(types.data?.languages ?? [{ code: "en", name: "English", native_name: "English" }]).map((l) => ({ value: l.code, label: l.native_name === l.name ? l.name : `${l.native_name} · ${l.name}` }))}
                  />
                </Field>
              </div>
            </>
          )}

          {busy && (
            <div className="space-y-2" aria-live="polite">
              <Progress value={phase === "reading" ? 100 : pct} />
              <p className="flex items-center gap-2 text-xs text-fg-subtle">
                {phase === "reading" ? (
                  <>
                    <Loader2 className="size-3.5 animate-spin" /> Reading your format. A PDF can take a little longer.
                  </>
                ) : (
                  <>Uploading… {pct}%</>
                )}
              </p>
            </div>
          )}

          {error && (
            <Notice
              tone="danger"
              title="Couldn't use this file"
              action={
                <Button size="sm" variant="secondary" onClick={() => void submit()}>
                  Try again
                </Button>
              }
            >
              {error}
            </Notice>
          )}
        </DialogBody>
        <DialogFooter>
          <Button
            variant="ghost"
            onClick={() => {
              if (busy) {
                abort.current?.abort();
                setPhase("idle");
              } else onOpenChange(false);
            }}
          >
            Cancel
          </Button>
          <Button variant="primary" onClick={() => void submit()} disabled={!file || busy} loading={busy}>
            Upload and read
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

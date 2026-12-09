"use client";

import * as React from "react";
import { Download, Printer } from "lucide-react";
import { Button, Notice, Skeleton } from "@/components/ui";
import { draftErrorMessage, fetchPreviewPdf } from "@/components/documents/draft-api";

/**
 * The exact pages that Word and PDF exports will have, produced by the same renderer as the exports.
 * Use it to check page breaks and layout before filing.
 */
export function PrintPreview({
  caseId,
  draftId,
  flush,
  onDownloadPdf,
}: {
  caseId: string;
  draftId: string;
  flush: () => Promise<boolean>;
  onDownloadPdf: () => void;
}) {
  const [state, setState] = React.useState<{ url: string | null; loading: boolean; error: string | null }>({ url: null, loading: true, error: null });
  const [nonce, setNonce] = React.useState(0);

  React.useEffect(() => {
    let alive = true;
    let url: string | null = null;
    const ctrl = new AbortController();
    setState({ url: null, loading: true, error: null });
    (async () => {
      try {
        const saved = await flush();
        if (!saved) throw new Error("Your latest changes couldn't be saved yet, so the preview would be out of date. Try again in a moment.");
        const blob = await fetchPreviewPdf(caseId, draftId, ctrl.signal);
        if (!alive) return;
        url = URL.createObjectURL(new Blob([blob], { type: "application/pdf" }));
        setState({ url, loading: false, error: null });
      } catch (err) {
        if (!alive || ctrl.signal.aborted) return;
        setState({ url: null, loading: false, error: draftErrorMessage(err, "Couldn't prepare the print preview.") });
      }
    })();
    return () => {
      alive = false;
      ctrl.abort();
      if (url) URL.revokeObjectURL(url);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caseId, draftId, nonce]);

  if (state.loading)
    return (
      <div className="flex size-full flex-col items-center gap-3 p-8" role="status" aria-live="polite">
        <p className="flex items-center gap-2 text-sm text-fg-muted">
          <Printer className="size-4" /> Preparing the print preview…
        </p>
        <Skeleton className="h-full w-full max-w-[640px]" />
      </div>
    );
  if (state.error || !state.url)
    return (
      <div className="flex size-full items-center justify-center p-6">
        <Notice
          tone="danger"
          title="Couldn't show the print preview"
          className="max-w-md"
          action={
            <div className="flex gap-2">
              <Button size="sm" variant="secondary" onClick={() => setNonce((n) => n + 1)}>
                Try again
              </Button>
              <Button size="sm" variant="ghost" onClick={onDownloadPdf}>
                <Download />
                Download PDF
              </Button>
            </div>
          }
        >
          {state.error}
        </Notice>
      </div>
    );
  return <iframe title="Print preview" src={`${state.url}#view=FitH&navpanes=0`} className="size-full border-0 bg-surface-sunken" />;
}

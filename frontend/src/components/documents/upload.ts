import { ApiError, UNAUTHORIZED_EVENT, getApiBaseUrl, getStoredToken } from "@/lib/api";

export interface UploadOptions {
  /** 0–100 while the bytes are sent. */
  onProgress?: (percent: number) => void;
  signal?: AbortSignal;
  /** Form field that carries the file (default "file"). */
  field?: string;
  /** Extra form fields. */
  fields?: Record<string, string>;
  timeoutMs?: number;
}

/**
 * Multipart upload with progress (fetch can't report upload progress).
 * Errors are ApiError with a message that is safe to show.
 */
export function uploadWithProgress<T>(path: string, file: File, opts: UploadOptions = {}): Promise<T> {
  const { onProgress, signal, field = "file", fields, timeoutMs = 180_000 } = opts;
  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${getApiBaseUrl()}${path}`);
    const token = getStoredToken();
    if (token) xhr.setRequestHeader("Authorization", `Bearer ${token}`);
    xhr.timeout = timeoutMs;

    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) onProgress(Math.min(100, Math.round((e.loaded / e.total) * 100)));
    };
    xhr.onload = () => {
      let body: unknown = null;
      try {
        body = xhr.responseText ? JSON.parse(xhr.responseText) : null;
      } catch {
        body = null;
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(body as T);
        return;
      }
      if (xhr.status === 401 && token) window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT));
      const detail = (body as { detail?: unknown } | null)?.detail;
      const text =
        typeof detail === "string"
          ? detail
          : xhr.status === 413
            ? "That file is too large."
            : xhr.status === 415
              ? "This file type isn't supported."
              : xhr.status === 401
                ? "Your session has ended. Please sign in again."
                : xhr.status >= 500
                  ? "Something went wrong on our side. Please try again."
                  : "The upload didn't go through. Please try again.";
      reject(new ApiError(text, xhr.status, detail));
    };
    xhr.onerror = () => reject(new ApiError("Can't reach CaseSaathi. Check your connection and try again.", 0));
    xhr.ontimeout = () => reject(new ApiError("That took too long. Please try again.", 504));
    xhr.onabort = () => reject(new DOMException("Aborted", "AbortError"));
    if (signal) {
      if (signal.aborted) {
        reject(new DOMException("Aborted", "AbortError"));
        return;
      }
      signal.addEventListener("abort", () => xhr.abort(), { once: true });
    }

    const form = new FormData();
    form.append(field, file);
    if (fields) for (const [k, v] of Object.entries(fields)) form.append(k, v);
    xhr.send(form);
  });
}

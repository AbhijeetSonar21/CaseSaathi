export function getApiBaseUrl(): string {
  if (process.env.NEXT_PUBLIC_API_URL) {
    return process.env.NEXT_PUBLIC_API_URL;
  }
  if (typeof window !== "undefined") {
    return `${window.location.protocol}//${window.location.hostname}:8000`;
  }
  return "http://localhost:8000";
}

export function getWsBaseUrl(): string {
  if (process.env.NEXT_PUBLIC_WS_URL) {
    return process.env.NEXT_PUBLIC_WS_URL;
  }
  if (typeof window !== "undefined") {
    const wsProto = window.location.protocol === "https:" ? "wss:" : "ws:";
    return `${wsProto}//${window.location.hostname}:8000`;
  }
  return "ws://localhost:8000";
}

export const TOKEN_STORAGE_KEY = "casesaathi_token";
/** Fired on window when the server rejects the session (expired or revoked token). */
export const UNAUTHORIZED_EVENT = "casesaathi:unauthorized";

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(TOKEN_STORAGE_KEY);
}

/** Error thrown by apiFetch. `message` is always safe to show to the user. */
export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(message: string, status: number, detail?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
  get isNetwork() {
    return this.status === 0;
  }
  get isNotFound() {
    return this.status === 404;
  }
  get isConflict() {
    return this.status === 409;
  }
}

const STATUS_MESSAGES: Record<number, string> = {
  400: "That request couldn't be processed.",
  401: "Your session has ended. Please sign in again.",
  403: "You don't have access to this.",
  404: "We couldn't find that. It may have been moved or deleted.",
  409: "This was changed by someone else. Refresh to see the latest version.",
  413: "That file is too large.",
  422: "Some details are missing or invalid.",
  429: "Too many requests right now. Please wait a moment and try again.",
  500: "Something went wrong on our side. Please try again.",
  502: "The service is temporarily unavailable. Please try again.",
  503: "The service is busy right now. Please try again in a moment.",
  504: "That took too long. Please try again.",
};

function detailToMessage(detail: unknown): string | null {
  if (!detail) return null;
  if (typeof detail === "string") return detail;
  // FastAPI validation errors: [{loc, msg, type}]
  if (Array.isArray(detail)) {
    const parts = detail
      .map((d) => {
        if (d && typeof d === "object" && "msg" in d) {
          const loc = Array.isArray((d as { loc?: unknown[] }).loc) ? (d as { loc: unknown[] }).loc : [];
          const field = loc.filter((x) => typeof x === "string" && x !== "body").pop();
          const msg = String((d as { msg: string }).msg).replace(/^Value error, /, "");
          return field ? `${humanField(String(field))}: ${msg}` : msg;
        }
        return null;
      })
      .filter(Boolean);
    return parts.length ? parts.join(" · ") : null;
  }
  if (typeof detail === "object" && detail && "message" in detail) {
    return String((detail as { message: unknown }).message);
  }
  return null;
}

function humanField(name: string) {
  const s = name.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export interface ApiFetchOptions extends RequestInit {
  /** Abort after this many milliseconds (default 120s). */
  timeoutMs?: number;
  /** Don't broadcast the unauthorized event on 401 (used by the login form). */
  skipAuthRedirect?: boolean;
}

async function rawFetch(path: string, options: ApiFetchOptions = {}): Promise<Response> {
  const { timeoutMs = 120_000, skipAuthRedirect, ...init } = options;
  const token = getStoredToken();
  const headers = new Headers(init.headers || {});
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const outerSignal = init.signal;
  if (outerSignal) {
    if (outerSignal.aborted) controller.abort();
    else outerSignal.addEventListener("abort", () => controller.abort(), { once: true });
  }

  let res: Response;
  try {
    res = await fetch(`${getApiBaseUrl()}${path}`, { ...init, headers, signal: controller.signal });
  } catch (err) {
    clearTimeout(timer);
    if (outerSignal?.aborted) throw err;
    if ((err as Error)?.name === "AbortError") {
      throw new ApiError("That took too long. Please try again.", 504);
    }
    throw new ApiError("Can't reach CaseSaathi. Check your connection and try again.", 0);
  }
  clearTimeout(timer);

  if (!res.ok) {
    let detail: unknown;
    try {
      const body = await res.json();
      detail = body?.detail ?? body;
    } catch {
      // non-JSON error body
    }
    if (res.status === 401 && !skipAuthRedirect && typeof window !== "undefined" && token) {
      window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT));
    }
    const message =
      (res.status === 401 && token && !skipAuthRedirect ? STATUS_MESSAGES[401] : null) ||
      detailToMessage(detail) ||
      STATUS_MESSAGES[res.status] ||
      `Request failed (${res.status})`;
    throw new ApiError(message, res.status, detail);
  }
  return res;
}

export async function apiFetch<T>(path: string, options: ApiFetchOptions = {}): Promise<T> {
  const res = await rawFetch(path, options);
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  if (!text) return undefined as T;
  try {
    return JSON.parse(text) as T;
  } catch {
    return text as unknown as T;
  }
}

/** Fetch a binary response (exports, previews, audio) with auth. */
export async function apiFetchBlob(path: string, options: ApiFetchOptions = {}): Promise<{ blob: Blob; filename: string | null; contentType: string | null }> {
  const res = await rawFetch(path, options);
  const blob = await res.blob();
  const disposition = res.headers.get("Content-Disposition") || "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition);
  return { blob, filename: match ? decodeURIComponent(match[1]) : null, contentType: res.headers.get("Content-Type") };
}

/** Trigger a browser download of an authenticated file. */
export async function downloadFile(path: string, fallbackName: string): Promise<void> {
  const { blob, filename } = await apiFetchBlob(path);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename || fallbackName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** Best-effort error message for any thrown value. */
export function errorMessage(err: unknown, fallback = "Something went wrong. Please try again."): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error && err.message) return err.message;
  return fallback;
}

export function formatTimeMMSS(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const mins = Math.floor(s / 60);
  const secs = s % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

/** Copy text to the clipboard, with a fallback for non-secure origins (LAN IPs). */
export async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // fall through
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    return ok;
  } catch {
    return false;
  }
}

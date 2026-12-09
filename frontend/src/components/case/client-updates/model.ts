import type { ClientUpdateItem } from "@/lib/types";

/** How an update reached the client (`mark-sent`). */
export type ShareChannel = "whatsapp" | "copy" | "email" | "other";

/** A client update as the API returns it. */
export interface ClientUpdateRecord extends ClientUpdateItem {
  language_name?: string | null;
  created_by?: string | null;
  created_by_name?: string | null;
  approved_by_name?: string | null;
  /** When and by whom it was shared with the client, and how. `sent_*` and `shared_*` carry the same facts. */
  sent_at?: string | null;
  sent_by?: string | null;
  sent_by_name?: string | null;
  sent_via?: ShareChannel | null;
  shared_at?: string | null;
  shared_by_name?: string | null;
  shared_via?: ShareChannel | null;
  /** On a newly written or translated draft only. */
  needs_review?: boolean;
  note?: string | null;
}

/** "Shared on WhatsApp by Adv. Sharma", "Copied by Adv. Sharma": the line under an update that has gone to the client. */
export function sharedLine(via: ShareChannel | null | undefined, name?: string | null): string {
  const by = name ? ` by ${name}` : "";
  switch (via) {
    case "whatsapp":
      return `Shared on WhatsApp${by}`;
    case "copy":
      return `Copied${by}`;
    case "email":
      return `Emailed${by}`;
    default:
      return `Shared${by}`;
  }
}

export const UPDATE_STATUS: Record<ClientUpdateItem["status"], { label: string; tone: "warning" | "success" | "info" }> = {
  draft: { label: "Awaiting approval", tone: "warning" },
  approved: { label: "Approved", tone: "success" },
  sent: { label: "Shared", tone: "info" },
};

/** "+91-98765 43210", "9876543210" → "919876543210" (India is assumed for a bare 10-digit number). */
export function whatsappDigits(phone?: string | null): string | null {
  const digits = (phone ?? "").replace(/\D/g, "");
  if (!digits) return null;
  if (digits.length === 10) return `91${digits}`;
  if (digits.length === 11 && digits.startsWith("0")) return `91${digits.slice(1)}`;
  return digits.length >= 11 ? digits : null;
}

/** wa.me link that opens a chat with the client (when their number is known) with the update typed in. */
export function whatsappUrl(phone: string | null | undefined, text: string): string {
  const to = whatsappDigits(phone);
  return `https://wa.me/${to ?? ""}?text=${encodeURIComponent(text)}`;
}

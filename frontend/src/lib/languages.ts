"use client";

import * as React from "react";
import { apiFetch } from "@/lib/api";

export interface Language {
  code: string; // short code used across the app: "hi", "mr", "te" …
  bcp47: string; // "hi-IN"
  name: string; // English name
  native: string; // name in its own script
  script: string;
  supports_speech: boolean;
  supports_translation: boolean;
  rtl?: boolean; // written right to left (Urdu, Sindhi, Kashmiri)
}

/** Offline fallback: English and the 22 languages of the Eighth Schedule. The server list (GET /api/languages) is the source of truth. */
export const FALLBACK_LANGUAGES: Language[] = [
  { code: "en", bcp47: "en-IN", name: "English", native: "English", script: "Latin", supports_speech: true, supports_translation: true },
  { code: "hi", bcp47: "hi-IN", name: "Hindi", native: "हिन्दी", script: "Devanagari", supports_speech: true, supports_translation: true },
  { code: "mr", bcp47: "mr-IN", name: "Marathi", native: "मराठी", script: "Devanagari", supports_speech: true, supports_translation: true },
  { code: "te", bcp47: "te-IN", name: "Telugu", native: "తెలుగు", script: "Telugu", supports_speech: true, supports_translation: true },
  { code: "ta", bcp47: "ta-IN", name: "Tamil", native: "தமிழ்", script: "Tamil", supports_speech: true, supports_translation: true },
  { code: "kn", bcp47: "kn-IN", name: "Kannada", native: "ಕನ್ನಡ", script: "Kannada", supports_speech: true, supports_translation: true },
  { code: "ml", bcp47: "ml-IN", name: "Malayalam", native: "മലയാളം", script: "Malayalam", supports_speech: true, supports_translation: true },
  { code: "gu", bcp47: "gu-IN", name: "Gujarati", native: "ગુજરાતી", script: "Gujarati", supports_speech: true, supports_translation: true },
  { code: "bn", bcp47: "bn-IN", name: "Bengali", native: "বাংলা", script: "Bengali", supports_speech: true, supports_translation: true },
  { code: "pa", bcp47: "pa-IN", name: "Punjabi", native: "ਪੰਜਾਬੀ", script: "Gurmukhi", supports_speech: true, supports_translation: true },
  { code: "od", bcp47: "od-IN", name: "Odia", native: "ଓଡ଼ିଆ", script: "Odia", supports_speech: true, supports_translation: true },
  { code: "ur", bcp47: "ur-IN", name: "Urdu", native: "اردو", script: "Perso-Arabic", supports_speech: true, supports_translation: true, rtl: true },
  { code: "as", bcp47: "as-IN", name: "Assamese", native: "অসমীয়া", script: "Bengali-Assamese", supports_speech: true, supports_translation: true },
  { code: "ne", bcp47: "ne-IN", name: "Nepali", native: "नेपाली", script: "Devanagari", supports_speech: true, supports_translation: true },
  { code: "kok", bcp47: "kok-IN", name: "Konkani", native: "कोंकणी", script: "Devanagari", supports_speech: true, supports_translation: true },
  { code: "mai", bcp47: "mai-IN", name: "Maithili", native: "मैथिली", script: "Devanagari", supports_speech: true, supports_translation: true },
  { code: "doi", bcp47: "doi-IN", name: "Dogri", native: "डोगरी", script: "Devanagari", supports_speech: true, supports_translation: true },
  { code: "brx", bcp47: "brx-IN", name: "Bodo", native: "बड़ो", script: "Devanagari", supports_speech: true, supports_translation: true },
  { code: "sa", bcp47: "sa-IN", name: "Sanskrit", native: "संस्कृतम्", script: "Devanagari", supports_speech: true, supports_translation: true },
  { code: "sd", bcp47: "sd-IN", name: "Sindhi", native: "سنڌي", script: "Perso-Arabic", supports_speech: true, supports_translation: true, rtl: true },
  { code: "ks", bcp47: "ks-IN", name: "Kashmiri", native: "کٲشُر", script: "Perso-Arabic", supports_speech: true, supports_translation: true, rtl: true },
  { code: "mni", bcp47: "mni-IN", name: "Manipuri (Meitei)", native: "ꯃꯅꯤꯄꯨꯔꯤ", script: "Meitei Mayek", supports_speech: true, supports_translation: true },
  { code: "sat", bcp47: "sat-IN", name: "Santali", native: "ᱥᱟᱱᱛᱟᱲᱤ", script: "Ol Chiki", supports_speech: true, supports_translation: true },
];

let cache: Language[] | null = null;
let inflight: Promise<Language[]> | null = null;

async function loadLanguages(): Promise<Language[]> {
  if (cache) return cache;
  if (!inflight) {
    inflight = apiFetch<{ languages?: Language[] } | Language[]>("/api/languages", { timeoutMs: 8000 })
      .then((res) => {
        const list = Array.isArray(res) ? res : res?.languages;
        cache = list && list.length ? list : FALLBACK_LANGUAGES;
        return cache;
      })
      .catch(() => {
        cache = FALLBACK_LANGUAGES;
        return cache;
      })
      .finally(() => {
        inflight = null;
      });
  }
  return inflight;
}

export function useLanguages() {
  const [languages, setLanguages] = React.useState<Language[]>(cache ?? FALLBACK_LANGUAGES);
  React.useEffect(() => {
    let alive = true;
    loadLanguages().then((l) => alive && setLanguages(l));
    return () => {
      alive = false;
    };
  }, []);
  return languages;
}

/** Normalise "HI", "hi-IN", "Hindi" → "hi". Unknown values are returned lower-cased. */
export function normalizeLanguage(value?: string | null): string {
  if (!value) return "en";
  const v = value.trim();
  const list = cache ?? FALLBACK_LANGUAGES;
  const lower = v.toLowerCase();
  const hit =
    list.find((l) => l.code === lower) ||
    list.find((l) => l.bcp47.toLowerCase() === lower) ||
    list.find((l) => l.name.toLowerCase() === lower) ||
    list.find((l) => l.native === v) ||
    list.find((l) => l.name.split(" (")[0].toLowerCase() === lower) ||
    list.find((l) => lower.startsWith(l.code + "-"));
  if (lower === "or" || lower === "or-in") return "od";
  if (lower === "santhali" || lower === "santal") return "sat";
  if (lower === "manipuri" || lower === "meitei") return "mni";
  return hit ? hit.code : lower;
}

export function getLanguage(value?: string | null): Language | undefined {
  const code = normalizeLanguage(value);
  return (cache ?? FALLBACK_LANGUAGES).find((l) => l.code === code);
}

/** "Marathi" for UI labels. */
export function languageName(value?: string | null): string {
  const l = getLanguage(value);
  return l ? l.name : (value || "").toUpperCase();
}

/** "मराठी · Marathi" (native first) for pickers. */
export function languageLabel(value?: string | null): string {
  const l = getLanguage(value);
  if (!l) return (value || "").toUpperCase();
  return l.code === "en" ? "English" : `${l.native} · ${l.name}`;
}

/** BCP-47 code for <html lang> / lang attributes so the correct font and shaping are used. */
export function languageTag(value?: string | null): string {
  const l = getLanguage(value);
  return l ? l.bcp47 : "en-IN";
}

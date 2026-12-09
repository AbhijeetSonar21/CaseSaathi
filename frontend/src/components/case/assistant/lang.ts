/**
 * Light script detection, so regional text gets the right `lang` (font and shaping) even when the
 * server doesn't say which language a passage is in. Devanagari is reported as Hindi (Marathi, Nepali, Konkani and
 * others share it); Bengali script as Bengali unless Assamese-only letters appear; Arabic script as Urdu unless
 * Sindhi- or Kashmiri-only letters appear.
 */
const RANGES: [number, number, string][] = [
  [0x0900, 0x097f, "hi"],
  [0x0980, 0x09ff, "bn"],
  [0x0a00, 0x0a7f, "pa"],
  [0x0a80, 0x0aff, "gu"],
  [0x0b00, 0x0b7f, "od"],
  [0x0b80, 0x0bff, "ta"],
  [0x0c00, 0x0c7f, "te"],
  [0x0c80, 0x0cff, "kn"],
  [0x0d00, 0x0d7f, "ml"],
  [0x0600, 0x06ff, "ur"],
  [0x0750, 0x077f, "ur"],
  [0xabc0, 0xabff, "mni"],
  [0x1c50, 0x1c7f, "sat"],
];

// Letters only one language of a shared script uses: Assamese ৰ ৱ (Bengali script); Sindhi ڄ ڃ ڇ ڊ ڌ ڍ ڏ ٺ ٻ ٽ ڀ ڙ ڪ ڳ ڱ ٿ
// and Kashmiri ٲ ٳ ۄ ؠ (Arabic script).
const ASSAMESE = /[\u09f0\u09f1]/;
const SINDHI = /[\u0684\u0683\u0687\u068a\u068c\u068d\u068f\u067a\u067b\u067d\u0680\u0699\u06aa\u06b3\u06b1\u067f]/;
const KASHMIRI = /[\u0672\u0673\u06c4\u0620]/;

/** The language code of the dominant Indian script in `text`, or "en" when it is mostly Latin. */
export function guessLanguage(text?: string | null): string {
  if (!text) return "en";
  const counts: Record<string, number> = {};
  let letters = 0;
  for (const ch of text) {
    const cp = ch.codePointAt(0) ?? 0;
    if (cp < 0x0250) {
      if (/[A-Za-z]/.test(ch)) letters++;
      continue;
    }
    const hit = RANGES.find(([a, b]) => cp >= a && cp <= b);
    if (hit) {
      counts[hit[2]] = (counts[hit[2]] ?? 0) + 1;
      letters++;
    }
  }
  const top = Object.entries(counts).sort((a, b) => b[1] - a[1])[0];
  if (!top || !letters) return "en";
  if (top[1] / letters <= 0.3) return "en";
  if (top[0] === "bn" && ASSAMESE.test(text)) return "as";
  if (top[0] === "ur" && KASHMIRI.test(text)) return "ks";
  if (top[0] === "ur" && SINDHI.test(text)) return "sd";
  return top[0];
}

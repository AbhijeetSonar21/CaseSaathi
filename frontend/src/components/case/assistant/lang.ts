/**
 * Light script detection, so regional text gets the right `lang` (font and shaping) even when the
 * server doesn't say which language a passage is in. Devanagari is reported as Hindi (Marathi shares it).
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
];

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
  return top[1] / letters > 0.3 ? top[0] : "en";
}

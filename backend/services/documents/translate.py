"""
Translation of document text between Indian languages, through the shared translation service
(services.translation: Sarvam first, Gemini fallback, number/identifier checks, Demo Mode fixtures).

If that service cannot be imported (a stripped-down deployment), the AI gateway is used directly
with a strict schema (purpose "translate").

`translate_texts` returns (texts, translated, error):
  translated=True   real translation (or an exact Demo Mode fixture)
  translated=False  the Demo Mode preview marker was added (only when allow_preview=True), or the
                    originals are returned unchanged because translation was not possible
Composed blocks (court header, cause title, verification, signature, ...) are NOT translated
here: they are re-composed by code in the target language (compose.recompose).
"""

from __future__ import annotations

import logging
from typing import Optional

from pydantic import BaseModel

from services import ai_gateway
from services import languages as langs

logger = logging.getLogger("casesaathi.documents.translate")


class _Item(BaseModel):
    id: int
    text: str


class _Batch(BaseModel):
    items: list[_Item]


async def _via_service(
    texts: list[str], target: str, source: Optional[str], allow_preview: bool
) -> Optional[tuple[list[str], bool, Optional[str]]]:
    try:
        from services import translation as tr  # type: ignore
    except Exception:
        return None
    fn = getattr(tr, "translate_texts", None)
    if fn is None:
        return None
    try:
        outcomes = await fn(list(texts), target, source_language=source)
    except getattr(tr, "TranslationUnavailable", ()) as exc:  # type: ignore[misc]
        return list(texts), False, str(exc) or "translation unavailable"
    except Exception as exc:  # fall through to the gateway
        logger.warning("services.translation.translate_texts failed: %s", exc)
        return None
    if len(outcomes) != len(texts):
        return None
    preview = any(getattr(o, "preview", False) for o in outcomes)
    if preview and not allow_preview:
        return list(texts), False, None
    return [o.text for o in outcomes], not preview, None


async def translate_texts(
    texts: list[str],
    target: str,
    source: Optional[str] = None,
    *,
    context: str = "Indian court document",
    allow_preview: bool = False,
) -> tuple[list[str], bool, Optional[str]]:
    target = langs.normalize_language(target) or target
    if not texts:
        return [], True, None
    source = langs.normalize_language(source) if source else None
    if source and source == target:
        return list(texts), True, None

    via = await _via_service(texts, target, source, allow_preview)
    if via is not None:
        return via

    tname = langs.english_name(target)
    sname = langs.english_name(source) if source else "the source language"
    prompt = (
        f"Translate each item from {sname} into {tname} ({langs.native_name(target)}), written in its native script.\n"
        f"Context: {context}. Keep the register formal and legal. Keep these exactly as written: numbers, dates, amounts, case numbers, "
        "section and article numbers, party names (a native-script transliteration of person names is acceptable but keep it consistent), "
        "placeholders in square brackets, and underscores used as blanks.\n"
        "Do not add, remove or reorder anything. Return every item with the same id.\n\n"
        + "\n".join(f"[{i}] {t}" for i, t in enumerate(texts))
    )
    res = await ai_gateway.generate_json(
        "translate",
        prompt=prompt,
        schema=_Batch,
        system="You are a precise legal translator for Indian court documents. You translate; you never summarise or add content.",
        mock=lambda: _Batch(items=[_Item(id=i, text=t) for i, t in enumerate(texts)]),
        timeout_s=45,
    )
    if not res.ok or res.data is None:
        return list(texts), False, res.error or "translation failed"
    by_id = {it.id: it.text for it in res.data.items}
    if set(by_id) != set(range(len(texts))):
        return list(texts), False, "translation returned an incomplete result"
    out = [by_id[i] for i in range(len(texts))]
    return out, res.model != "mock", None

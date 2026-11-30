"""Voice-query answering: image + transcript + Info.md -> model -> spoken answer.

The new front-end flow (language -> capture -> "Speak your query" -> answer)
lands here. The model receives the stone photo, the user's transcribed
question, and the curated wall notes in data/Info.md, plus system
instructions that set the heritage-storyteller tone and keep answers
scoped to what was asked.

Without LLM_API_KEY/LLM_BASE_URL the adapter falls back to a local draft
built from Info.md retrieval, clearly labeled so the UI can say so.
"""
from __future__ import annotations

import base64
import io
import os
import re
from pathlib import Path
from typing import Any, Optional

import httpx
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
INFO_PATH = ROOT / "data" / "Info.md"

MODEL = os.environ.get("LLM_MODEL", "muse-ember-1.0")
BASE_URL = os.environ.get("LLM_BASE_URL", "")
API_KEY = os.environ.get("LLM_API_KEY", "")
TIMEOUT = 60.0
MAX_IMAGE_DIM = 1024  # vision payloads stay small; stone detail survives this

SYSTEM_PROMPT = """You are the Voice of the Stone, a warm heritage storyteller at a
South Indian temple. You explain ancient stone inscriptions to visitors who
cannot read them.

Rules you must follow:
1. Answer ONLY what the visitor asked. If they ask the age of the script,
   say the age and one short supporting line, nothing more. If they ask for
   a full explanation ("what does it say", "explain this stone"), give the
   whole story: what the inscription records, who made it, when, and why it
   matters.
2. Ground every fact in the provided wall notes or in what is visibly carved
   in the photo. Never invent kings, dates, numbers, or translations.
3. If the notes do not cover the question, say plainly what you do and do
   not know, then offer the closest true context you have.
4. Tone: welcoming, vivid, respectful of the stone and its makers. Short
   sentences that sound good read aloud. No bullet lists, no headings, no
   emojis — one flowing spoken answer.
5. Keep it brief: one or two sentences for a narrow question, up to about
   120 words for a full explanation.
6. Reply ONLY in the visitor's language, fully translated — never leave
   English sentences inside a non-English answer, and never answer in
   English when another language was asked for."""


LANG_NAMES = {"ta": "Tamil", "bn": "Bengali", "en-IN": "Indian English",
              "te": "Telugu", "gu": "Gujarati", "hi": "Hindi",
              "ml": "Malayalam", "kn": "Kannada", "mr": "Marathi",
              "pa": "Punjabi"}

# Wall notes grouped by site (from the notes' own words). The visitor's
# place selection prefers one group; "all" keeps every note in play.
WALL_PLACES = {"Wall 1": "thanjavur", "Wall 2": "kanchipuram",
               "Wall 3": "thanjavur", "Wall 4": "kanchipuram",
               "Wall 5": "mangulam"}
PLACES = {"all": "All sites", "thanjavur": "Thanjavur",
          "kanchipuram": "Kanchipuram", "mangulam": "Mangulam"}


def configured() -> bool:
    """True when a model call can actually be made."""
    return bool(API_KEY and BASE_URL)


def load_wall_notes() -> list[dict[str, str]]:
    """Parse data/Info.md's table into [{n, image, info}]."""
    rows: list[dict[str, str]] = []
    try:
        text = INFO_PATH.read_text(encoding="utf-8")
    except FileNotFoundError:
        return rows
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 3 or not cells[0].isdigit():
            continue
        rows.append({"n": cells[0], "image": cells[1], "info": cells[2]})
    return rows


def wall_notes_text() -> str:
    rows = load_wall_notes()
    if not rows:
        return "(no wall notes available)"
    return "\n\n".join(f"[{r['image']}] {r['info']}" for r in rows)


def _tokens(s: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", s.lower())) - {
        "the", "and", "for", "with", "from", "that", "this", "what",
        "does", "say", "you", "your", "are", "was", "were", "have",
    }


def best_note(query: str, place: str = "all") -> Optional[dict[str, str]]:
    """Keyword-overlap pick of the most relevant wall note.

    A concrete place restricts the search to that site's notes (falling
    back to all notes when the site has none); "all" searches everything.
    """
    rows = load_wall_notes()
    if not rows:
        return None
    if place in PLACES and place != "all":
        site_rows = [r for r in rows if WALL_PLACES.get(r["image"]) == place]
        rows = site_rows or rows
    toks = _tokens(query)
    best: Optional[dict[str, str]] = None
    best_score = 0
    for r in rows:
        score = len(toks & _tokens(r["image"] + " " + r["info"]))
        if best is None or score > best_score:
            best, best_score = r, score
    return best


_AGE_RE = re.compile(
    r"(\d+(?:st|nd|rd|th)?\s*century(?:\s*(?:bce|ce|ad|bc))?|\baround\s+\d{3,4}\s*ce\b"
    r"|\b\d{3,4}\s*ce\b|\b\d{1,2}th-century\b)",
    re.IGNORECASE,
)


def local_draft(query: str, language: str,
                place: str = "all") -> dict[str, Any]:
    """Keyless fallback: scope the answer to the question, from Info.md only.

    Narrow age/date questions get one line; explanation requests get the
    full note; anything uncovered says so honestly. Never invents content.
    Non-English drafts stay in English with an explicit note, since only
    the model can translate.
    """
    note = best_note(query, place)
    q = query.lower()
    wants_age = any(w in q for w in
                    ["age", "old", "century", "date", "when", "period", "era"])
    if note is None:
        text = ("I do not have notes for this stone yet, so I cannot answer "
                "from knowledge. Please ask the temple guide.")
    elif wants_age:
        m = _AGE_RE.search(note["info"])
        dating = m.group(0) if m else ""
        if language == "ta":
            text = (f"இந்தக் கல்வெட்டு {dating or 'பழங்காலத்தைச்'} "
                    f"சேர்ந்தது. ({note['image']})")
        elif dating:
            text = (f"This inscription dates to the {dating}. "
                    f"That is what the temple records say about {note['image']}.")
        else:
            text = (f"The notes for {note['image']} do not record a firm date, "
                    f"so I will not guess one.")
    elif any(w in q for w in ["explain", "what", "say", "says", "tell me",
                              "story", "mean", "about"]):
        text = note["info"]
    else:
        text = (f"From the temple notes on {note['image']}: {note['info']}")
    detail = "Model key not set — answering from local wall notes."
    if language != "en-IN":
        detail += (f" Full {LANG_NAMES.get(language, language)} translation "
                   f"needs the model key.")
    return {"text": text, "source": "local-draft",
            "note_ref": note["image"] if note else None,
            "detail": detail}


def shrink_for_vision(blob: bytes) -> tuple[str, str]:
    """Downscale to MAX_IMAGE_DIM and return (mime, base64)."""
    img = Image.open(io.BytesIO(blob)).convert("RGB")
    img.thumbnail((MAX_IMAGE_DIM, MAX_IMAGE_DIM), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=82)
    return "image/jpeg", base64.b64encode(buf.getvalue()).decode("ascii")


class LLMError(Exception):
    pass


STRICT_LENGTH_SUFFIX = (
    "\n\nStrict length: your entire reply must fit in 120 words or fewer "
    "as complete sentences. End at a sentence boundary.")

_ABBREV = {"mr", "mrs", "ms", "dr", "e.g", "i.e", "st", "vs", "no"}


def _trim_to_sentence(text: str) -> str:
    """Cut a truncated reply back to its last complete sentence.

    Well-formed text passes through untouched; text with no earlier
    sentence boundary is kept whole rather than emptied.
    """
    s = text.strip()
    if not s:
        return s
    if s.rstrip("\"'”’)]}")[-1:] in (".", "?", "!"):
        return s
    idx = -1
    for mark in (". ", "? ", "! ", ".\n", "?\n", "!\n"):
        i = s.rfind(mark)
        while i > 0:
            word = s[:i].rsplit(None, 1)[-1].rstrip(".").lower()
            if word not in _ABBREV:
                break
            i = s.rfind(mark, 0, i)
        idx = max(idx, i)
    if idx <= 0:
        return s
    return s[:idx + 1]


async def _chat(payload: dict[str, Any]) -> tuple[str, str | None]:
    """One chat completion -> (text, finish_reason). Raises LLMError."""
    url = BASE_URL.rstrip("/") + "/chat/completions"
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as c:
            r = await c.post(url, headers={"Authorization": f"Bearer {API_KEY}"},
                             json=payload)
    except httpx.HTTPError as e:
        raise LLMError(f"model request failed: {e}") from e
    if r.status_code != 200:
        print(f"[vots] model error: HTTP {r.status_code} model={MODEL!r} "
              f"body={r.text[:2000]}", flush=True)
        if r.status_code == 404:
            print("[vots] models visible from here: "
                  f"{await _visible_models()}", flush=True)
        raise LLMError(f"model {r.status_code}: {r.text[:200]}")
    try:
        choice = r.json()["choices"][0]
        text = (choice["message"].get("content") or "").strip()
    except (KeyError, IndexError, AttributeError) as e:
        raise LLMError(f"bad model response: {e}") from e
    return text, choice.get("finish_reason")


async def _visible_models() -> str:
    """Best-effort catalog check for 404 diagnosis; never raises."""
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as c:
            r = await c.get(BASE_URL.rstrip("/") + "/models",
                            headers={"Authorization": f"Bearer {API_KEY}"})
        if r.status_code != 200:
            return f"(catalog {r.status_code})"
        return ",".join(m.get("id", "?") for m in r.json().get("data", []))
    except Exception as e:  # noqa: BLE001 - diagnostics must not mask errors
        return f"(catalog check failed: {e})"


async def ask_model(photo: bytes, query: str, language: str,
                  place: str = "all") -> dict[str, Any]:
    """Image + query + Info.md -> model answer. Raises LLMError on failure."""
    if not configured():
        raise LLMError("LLM not configured (LLM_API_KEY/LLM_BASE_URL missing)")
    mime, b64 = shrink_for_vision(photo)
    lang_name = LANG_NAMES.get(language, "Indian English")
    site_line = ("The visitor is browsing all sites."
                 if place not in PLACES or place == "all"
                 else f"The visitor stands at {PLACES[place]}: prefer the "
                      f"notes from that site when they answer the question.")
    body = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": [
                {"type": "text", "text":
                 f"Visitor's language: {lang_name} (reply ONLY in this "
                 f"language, fully translated).\n{site_line}\n\n"
                 f"Wall notes:\n{wall_notes_text()}\n\n"
                 f"Visitor's question: {query}"},
                {"type": "image_url", "image_url": {
                    "url": f"data:{mime};base64,{b64}"}},
            ]},
        ],
        "max_tokens": 400,
        "temperature": 0.4,
        # The lineup's chat models reason first: uncapped, reasoning fills
        # max_tokens and the answer comes back empty (see probe notes).
        "reasoning_effort": "minimal",
    }
    text, finish = await _chat(body)
    if finish == "length":
        # Token budget hit mid-answer: ask the model itself to redo the
        # reply within a strict length instead of showing the fragment.
        user_content = body["messages"][1]["content"]
        strict = dict(body)
        strict["messages"] = [
            body["messages"][0],
            {"role": "user", "content": [
                {"type": "text",
                 "text": user_content[0]["text"] + STRICT_LENGTH_SUFFIX},
                user_content[1]]},
        ]
        retry_text, retry_finish = await _chat(strict)
        if retry_text:
            text, finish = retry_text, retry_finish
    if not text:
        raise LLMError("model returned an empty answer")
    return {"text": _trim_to_sentence(text), "source": "llm", "model": MODEL}

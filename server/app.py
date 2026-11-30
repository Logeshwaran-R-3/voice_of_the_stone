"""Voice of the Stone - R2 server (one container: API + static client).

SRS v0.2 (docs/srs.md): voice-query flow plus the retained legacy
session state machine, Reading Report schema,
threshold-gated explanation, entity-overlap retrieval over the 8-entry
corpus. Stock Tamil Tesseract is the placeholder reader (labeled stub
fallback when its data is missing); LLM explanation and Gnani voice sit
behind key guards until their tasks land.
"""
from __future__ import annotations

import json
import os
import re
import sys
import uuid
from enum import Enum
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    """Local-dev convenience: read repo-root .env (Render uses dashboard env).

    Runs before the imports below, because llm/speech read their keys and
    base URLs at import time — loading .env any later would leave local
    runs silently unconfigured.
    """
    path = ROOT / ".env"
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip("'\""))


_load_dotenv()

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ocr import (
    READ_MIN_SCORE,
    InvalidImageError,
    StubRecognizer,
    TesseractRecognizer,
    ensure_local_tessdata,
    tesseract_available,
)
from speech import Speech, SpeechError, TTS_MODEL, voice_for
import llm as voice_llm

DATA = ROOT / "data" / "mvp"

with open(DATA / "corpus.json", encoding="utf-8") as f:
    CORPUS = json.load(f)["entries"]
with open(DATA / "photos.json", encoding="utf-8") as f:
    PHOTOS = {p["id"]: p for p in json.load(f)["photos"]}
try:
    with open(DATA / "ta.json", encoding="utf-8") as f:
        TA_SUMMARIES = json.load(f)
except FileNotFoundError:
    TA_SUMMARIES = {}

# Provisional until the first calibration run sets it (T-010).
THRESHOLD = READ_MIN_SCORE
MAX_IMAGE_BYTES = 10_000_000

# MVP closed sets (Q3 narrow scope: Tamil + Indian English, photo path only).
LANGUAGES = {"tamil": "ta", "indian english": "en-IN", "english": "en-IN"}
MODES = {"photo", "upload"}

app = FastAPI(title="Voice of the Stone (MVP)")


@app.middleware("http")
async def cache_headers(request, call_next):
    """Fresh assets without hard refreshes.

    Filenames never change (no build fingerprinting), so the shell must
    revalidate every load: entry HTML and the service worker are
    explicitly no-cache, and static files revalidate cheaply via ETag.
    """
    resp = await call_next(request)
    path = request.url.path
    if path in ("/", "/sw.js") or path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


def _key_fp(value: str) -> str:
    """Non-secret fingerprint: first chars plus length, never the key."""
    return f"{value[:9]}…len{len(value)}" if value else "(unset)"


# Boot banner: proves exactly which credentials the process received.
# Key values never appear here; %r quoting exposes stray whitespace.
print(f"[vots] keys: gnani={_key_fp(os.environ.get('GNANI_API_KEY', ''))} "
      f"llm={_key_fp(os.environ.get('LLM_API_KEY', ''))} "
      f"model={os.environ.get('LLM_MODEL', 'muse-ember-1.0')!r} "
      f"llm_base={os.environ.get('LLM_BASE_URL', '')!r} "
      f"tts={TTS_MODEL}", flush=True)


# ---------------------------------------------------------------- models
class ScopeLabel(str, Enum):
    in_scope = "in-scope"
    out_of_scope = "out-of-scope"
    no_text = "no-text"


class State(str, Enum):
    start = "start"
    q1 = "onboarding_q1"
    q2 = "onboarding_q2"
    capture = "capture"
    processing = "processing"
    confirmation = "confirmation"
    explanation = "explanation"
    followup = "follow-up"


class Glyph(BaseModel):
    char: str
    conf: float
    status: str = "ok"  # ok | unrecognized | seam-disagree


class Line(BaseModel):
    line_id: int
    region: dict[str, Any] = Field(default_factory=dict)
    text: str = ""
    glyphs: list[Glyph] = Field(default_factory=list)
    calibrated_score: float = 0.0
    status: str = "unreadable"  # read | unsure | unreadable (SRS FR-010)


class Claim(BaseModel):
    id: str
    text: str
    tag: str  # stone | published | interpretation


class Report(BaseModel):
    report_id: str
    session_id: str
    label: str = "machine reading, unverified"  # SRS FR-009
    accuracy_note: str = ""
    model_versions: dict[str, str]
    scope_result: dict[str, Any]
    lines: list[Line]
    seams: list[dict[str, Any]] = Field(default_factory=list)
    continuation_flag: bool = False
    retrieval_match: Optional[dict[str, Any]] = None
    coverage: dict[str, int]
    claims: list[Claim] = Field(default_factory=list)


class Session(BaseModel):
    id: str
    state: State = State.start
    language: Optional[str] = None
    mode: Optional[str] = None
    report: Optional[Report] = None


SESSIONS: dict[str, Session] = {}


def get_session(sid: str) -> Session:
    try:
        return SESSIONS[sid]
    except KeyError:
        raise HTTPException(404, "unknown session")


def need_state(s: Session, *allowed: State) -> None:
    if s.state not in allowed:
        raise HTTPException(409, f"state is {s.state}, need one of {[a.value for a in allowed]}")


# ------------------------------------------------------- recognizer select
ensure_local_tessdata(ROOT)  # dev copy of tam data, if the system lacks it
if tesseract_available():
    RECOGNIZER = TesseractRecognizer()
else:  # the reader always works: labeled stub until Tamil data is installed
    print("tesseract Tamil data missing; photo path uses the stub reader",
          file=sys.stderr)
    RECOGNIZER = StubRecognizer()

SPEECH = Speech()
AUDIO_CACHE: dict[str, tuple[str, str, str]] = {}  # id -> (sentence, language, voice)

NUMBER_WORDS = {"0": "zero", "1": "one", "2": "two", "3": "three", "4": "four",
                "5": "five", "6": "six", "7": "seven", "8": "eight", "9": "nine",
                "10": "ten", "11": "eleven", "12": "twelve", "13": "thirteen",
                "14": "fourteen", "15": "fifteen", "16": "sixteen",
                "17": "seventeen", "18": "eighteen", "19": "nineteen",
                "20": "twenty"}


def sayable(text: str) -> str:
    """Spell out small numbers so TTS reads them as words, not digits."""
    return re.sub(r"\b\d+\b", lambda m: NUMBER_WORDS.get(m.group(0), m.group(0)), text)


def split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", text) if p.strip()]
    out: list[str] = []
    for p in parts:
        while len(p) > 450:  # keep each TTS call short; split on word boundary
            cut = p.rfind(" ", 0, 450)
            cut = cut if cut > 0 else 450
            out.append(p[:cut])
            p = p[cut:].strip()
        out.append(p)
    return out


def audio_payload(text: str, language: str,
                  persona: str = "kannan") -> dict[str, Any]:
    if not SPEECH.configured:
        return {"status": "stubbed",
                "detail": "Gnani TTS wires up when the API key is provided."}
    if len(AUDIO_CACHE) > 500:
        AUDIO_CACHE.clear()
    voice = voice_for(persona, language)
    sentences = []
    for sent in split_sentences(sayable(text)):
        aid = uuid.uuid4().hex[:12]
        AUDIO_CACHE[aid] = (sent, language, voice)
        sentences.append({"id": aid, "url": f"/api/audio/{aid}"})
    return {"status": "ready", "sentences": sentences}


VOICE_KEYWORDS = {
    "q1": {"tamil": ["tamil", "tamizh", "thamil"],
           "english": ["english", "angilam", "ingili"]},
    "q2": {"photo": ["photo", "upload", "picture", "camera", "file"]},
}
VOICE_DEFAULT = {"q1": "tamil", "q2": "photo"}


def match_voice(transcript: str, question: str) -> tuple[Optional[str], float]:
    toks = _tokens(transcript)
    for value, keys in VOICE_KEYWORDS[question].items():
        if toks & set(keys):
            return value, 1.0
    return None, 0.0


# ------------------------------------------------------------- retrieval
def _tokens(s: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", s.lower())) - {
        "the", "and", "for", "with", "from", "that", "this", "into",
    }


def retrieve(reading_text: str) -> Optional[dict[str, Any]]:
    """Entity-overlap match of a reading against corpus entries."""
    toks = _tokens(reading_text)
    best: Optional[dict[str, Any]] = None
    for e in CORPUS:
        bag = " ".join(e["translation"] + [e["intro"]] +
                       e["entities"]["persons"] + e["entities"]["places"] +
                       e["entities"]["numbers"])
        overlap = toks & _tokens(bag)
        sim = len(overlap) / max(1, len(toks))
        if best is None or sim > best["similarity"]:
            best = {"inscription_id": e["id"], "ref": f"SII II No. {e['sii_no']}",
                    "similarity": round(sim, 3)}
    if best and best["similarity"] >= 0.2:
        return best
    return None


# ------------------------------------------------------------ pipeline
def _accuracy_note(reader: str) -> str:
    if reader.startswith("tesseract-"):
        return ("stock Tesseract Tamil; thresholds uncalibrated (T-010), "
                "CER unevaluated (T-008)")
    if reader.startswith("demo-"):
        return "demo corpus reading; photo-to-text pairing unverified"
    return "canned stub reading; not machine output"


def build_report(session_id: str, reading: dict[str, Any],
                 demo_entry: Optional[dict[str, Any]] = None) -> Report:
    lines = []
    for i, ln in enumerate(reading["lines"], 1):
        score = ln["score"]
        if score >= THRESHOLD:
            status = "read"
        elif ln["text"]:
            status = "unsure"
        else:
            status = "unreadable"
        glyphs = ([Glyph(char="?", conf=score, status="unrecognized")]
                  if not ln["text"] else [])
        lines.append(Line(line_id=i, text=ln["text"], glyphs=glyphs,
                          calibrated_score=score, status=status))
    counts = {"read": 0, "unsure": 0, "unreadable": 0}
    for ln in lines:
        counts[ln.status] += 1
    match = ({"inscription_id": demo_entry["id"],
              "ref": f"SII II No. {demo_entry['sii_no']}", "similarity": 1.0}
             if demo_entry else retrieve(" ".join(ln.text for ln in lines)))
    reader = reading.get("reader", RECOGNIZER.name)
    return Report(
        report_id=uuid.uuid4().hex[:12],
        session_id=session_id,
        accuracy_note=_accuracy_note(reader),
        model_versions={"recognizer": reader, "scope_clf": "stub-0.1",
                        "calibrator": "provisional-0.6"},
        scope_result=reading["scope"],
        lines=lines,
        continuation_flag=False,
        retrieval_match=match,
        coverage={**counts, "total": len(lines)},
    )


def explain(report: Report, language: str) -> dict[str, Any]:
    """Threshold-gated explanation (Q8). Claims carry truthfulness tags."""
    cov = report.coverage
    read = [ln for ln in report.lines if ln.status == "read"]
    mean_score = (sum(ln.calibrated_score for ln in read) / len(read)
                  if read else 0.0)
    coverage_text = (f"I could read {cov['read']} of {cov['total']} lines "
                     f"confidently.")
    if cov["unsure"]:
        coverage_text += f" {cov['unsure']} unsure."
    claims: list[Claim] = [Claim(id="c0", text=coverage_text, tag="stone")]
    recovery = None
    entry = None
    if report.retrieval_match:
        entry = next((e for e in CORPUS
                      if e["id"] == report.retrieval_match["inscription_id"]), None)
    if mean_score >= THRESHOLD and entry:
        for i, para in enumerate(entry["translation"], 1):
            claims.append(Claim(id=f"c{i}", text=para, tag="published"))
        if entry.get("translation_partial"):
            claims.append(Claim(id="cx", text=("Part of this translation is missing "
                                              "from the scan; I am skipping the gap, not guessing it."),
                                tag="stone"))
    elif mean_score >= THRESHOLD:
        for ln in read:
            claims.append(Claim(id=f"c{ln.line_id}", text=f"Line {ln.line_id}: {ln.text}",
                                tag="stone"))
        claims.append(Claim(id="cx", text=("No published match found, so this is "
                                          "reading only."), tag="stone"))
    else:
        for ln in read:
            claims.append(Claim(id=f"c{ln.line_id}", text=f"Line {ln.line_id}: {ln.text}",
                                tag="stone"))
        claims.append(Claim(id="cx", text=("That is all I could read reliably. "
                                          "A clearer photo may help."), tag="stone"))
        recovery = {"action": "recapture",
                    "reason": "below confidence threshold",
                    "guidance": "Hold steady, add light, and keep the text square in frame."}
    report.claims = claims
    if language == "ta":
        flag: str = "unverified"
        summary = (TA_SUMMARIES.get(entry["id"]) if entry else None) or \
            "[Tamil rendering not yet available for this reading.]"
        text = f"{claims[0].text}\n{summary}"
    else:
        flag = "verified"
        text = "\n".join(c.text for c in claims)
    return {"claims": [c.model_dump() for c in claims], "text": text,
            "language": language, "quality_flag": flag,
            "audio": audio_payload(text, language),
            "recovery": recovery,
            "retrieval_match": report.retrieval_match}

# ------------------------------------------------------------ endpoints
class OnboardingIn(BaseModel):
    question: str  # q1 | q2
    mode: str  # voice | button
    value: Optional[str] = None


@app.post("/api/sessions")
def create_session() -> dict[str, str]:
    s = Session(id=uuid.uuid4().hex[:12], state=State.q1)
    SESSIONS[s.id] = s
    return {"session_id": s.id, "state": s.state.value,
            "prompt": "Vanakkam. Hello. Which language should I speak? / Naan eppadi pesa?."}


@app.post("/api/sessions/{sid}/onboarding")
def onboarding(sid: str, body: OnboardingIn) -> dict[str, Any]:
    s = get_session(sid)
    if body.question == "q1":
        need_state(s, State.q1)
        if body.mode == "voice":
            # STT stub: never confident -> client highlights guess, requires tap.
            return {"accepted": False, "guess": "tamil", "confidence": 0.0,
                    "requires_tap": True, "state": s.state.value,
                    "detail": "Voice heard; tap to confirm. (STT stub: Gnani key pending.)"}
        code = LANGUAGES.get((body.value or "").strip().lower())
        if not code:
            raise HTTPException(400, "choose Tamil or Indian English")
        s.language = code
        s.state = State.q2
        return {"accepted": True, "language": s.language, "state": s.state.value}
    if body.question == "q2":
        need_state(s, State.q2)
        if body.mode == "voice":
            return {"accepted": False, "guess": "photo", "confidence": 0.0,
                    "requires_tap": True, "state": s.state.value,
                    "detail": "Voice heard; tap to confirm. (STT stub: Gnani key pending.)"}
        if (body.value or "").strip().lower() not in MODES:
            raise HTTPException(400, "MVP supports photo upload only")
        s.mode = "photo"
        s.state = State.capture
        return {"accepted": True, "mode": s.mode, "state": s.state.value}
    raise HTTPException(400, "question must be q1 or q2")


@app.post("/api/sessions/{sid}/captures")
async def capture(sid: str, demo_entry: Optional[str] = Form(None),
                  photo: Optional[UploadFile] = File(None)) -> dict[str, Any]:
    s = get_session(sid)
    need_state(s, State.capture)
    s.state = State.processing
    entry = None
    if demo_entry:
        entry = next((e for e in CORPUS if e["id"] == demo_entry), None)
        if entry is None:
            s.state = State.capture
            raise HTTPException(400, "unknown demo_entry id")
        reading = {"reader": "demo-corpus-0.1",
                   "scope": {"label": "in-scope", "confidence": 0.9},
                   "lines": [{"text": f"[demo] {p[:80]}", "score": 0.9}
                             for p in entry["translation"][:3]] or
                   [{"text": "", "score": 0.1}]}
    elif photo is not None:
        blob = await photo.read()
        if not blob:
            s.state = State.capture
            raise HTTPException(400, "empty photo upload")
        if len(blob) > MAX_IMAGE_BYTES:
            s.state = State.capture
            raise HTTPException(413, "photo too large")
        try:
            reading = RECOGNIZER.read(blob, photo.filename or "upload.jpg")
        except InvalidImageError:
            s.state = State.capture
            raise HTTPException(400, "not a decodable image")
    else:
        s.state = State.capture
        raise HTTPException(400, "send a photo or a demo_entry id")
    if reading["scope"]["label"] != "in-scope":
        s.state = State.capture
        return {"state": s.state.value, "failure": {
            "kind": "wrong-script" if reading["scope"]["label"] == "out-of-scope"
                    else "no-text",
            "message": "I could not find Chola-era Tamil text in that photo."}}
    s.report = build_report(s.id, reading, entry)
    s.state = State.confirmation
    return {"state": s.state.value, "report": s.report.model_dump()}


@app.get("/api/sessions/{sid}/report")
def get_report(sid: str) -> dict[str, Any]:
    s = get_session(sid)
    need_state(s, State.confirmation, State.explanation, State.followup)
    assert s.report is not None
    return {"state": s.state.value, "report": s.report.model_dump()}


class DecisionIn(BaseModel):
    decision: str  # accept | recapture


@app.post("/api/sessions/{sid}/decision")
def decide(sid: str, body: DecisionIn) -> dict[str, Any]:
    s = get_session(sid)
    need_state(s, State.confirmation)
    if body.decision == "recapture":
        s.state = State.capture
        s.report = None
        return {"state": s.state.value}
    if body.decision != "accept":
        raise HTTPException(400, "decision must be accept or recapture")
    assert s.report is not None and s.language is not None
    s.state = State.explanation
    return {"state": s.state.value, **explain(s.report, s.language)}


class ExplainIn(BaseModel):
    language: str  # re-render from stored report; never re-runs recognition


@app.post("/api/sessions/{sid}/explain")
def re_explain(sid: str, body: ExplainIn) -> dict[str, Any]:
    s = get_session(sid)
    need_state(s, State.explanation, State.followup)
    assert s.report is not None
    code = LANGUAGES.get(body.language.strip().lower(), body.language)
    if code not in ("ta", "en-IN"):
        raise HTTPException(400, "MVP languages: Tamil, Indian English")
    s.language = code
    s.state = State.followup
    return {"state": s.state.value, **explain(s.report, code)}


@app.post("/api/sessions/{sid}/voice")
async def voice_answer(sid: str, question: str = Form(...),
                       audio: UploadFile = File(...)) -> dict[str, Any]:
    """One 5s onboarding clip -> closed-set match. Never auto-accepts unsure."""
    s = get_session(sid)
    if question == "q1":
        need_state(s, State.q1)
    elif question == "q2":
        need_state(s, State.q2)
    else:
        raise HTTPException(400, "question must be q1 or q2")
    blob = await audio.read()
    transcript = ""
    if blob:
        try:
            transcript = await SPEECH.transcribe(blob)
        except SpeechError:
            transcript = ""
    value, conf = match_voice(transcript, question)
    if value and conf >= 1.0:
        if question == "q1":
            s.language = "ta" if value == "tamil" else "en-IN"
            s.state = State.q2
            return {"accepted": True, "language": s.language,
                    "state": s.state.value, "heard": transcript}
        s.mode = "photo"
        s.state = State.capture
        return {"accepted": True, "mode": s.mode, "state": s.state.value,
                "heard": transcript}
    return {"accepted": False, "guess": value or VOICE_DEFAULT[question],
            "confidence": 0.0, "requires_tap": True, "state": s.state.value,
            "heard": transcript,
            "detail": "Voice heard; tap to confirm."}


@app.get("/api/audio/{aid}")
async def audio(aid: str) -> Response:
    try:
        text, language, voice = AUDIO_CACHE[aid]
    except KeyError:
        raise HTTPException(404, "unknown audio")
    try:
        blob = await SPEECH.synthesize(text, language, voice)
    except SpeechError as e:
        raise HTTPException(503, f"speech unavailable: {e}")
    return Response(content=blob, media_type="audio/wav")


@app.get("/api/corpus")
def corpus() -> dict[str, Any]:
    out = []
    for e in CORPUS:
        photo = PHOTOS.get(e["photo_id"], {})
        out.append({"id": e["id"], "sii_no": e["sii_no"], "king": e["king"],
                    "location": e["location"], "intro": e["intro"],
                    "translation_partial": e.get("translation_partial", False),
                    "photo": {"url": photo.get("url"), "title": photo.get("title"),
                              "artist": photo.get("artist"),
                              "license": photo.get("license")}})
    return {"entries": out, "pairing_status": "unverified"}


# ------------------------------------------------- voice-query flow
# Language -> capture -> "Speak your query" -> answer. Sessionless: the
# browser keeps the interaction history; the server only answers + speaks.
QUERY_LANGUAGES = {"ta": "ta", "tamil": "ta", "tamizh": "ta",
                   "bn": "bn", "bengali": "bn", "bangla": "bn",
                   "en-in": "en-IN", "en": "en-IN", "english": "en-IN",
                   "indian english": "en-IN",
                   "te": "te", "telugu": "te",
                   "gu": "gu", "gujarati": "gu",
                   "hi": "hi", "hindi": "hi",
                   "ml": "ml", "malayalam": "ml",
                   "kn": "kn", "kannada": "kn",
                   "mr": "mr", "marathi": "mr",
                   "pa": "pa", "punjabi": "pa"}


def _query_lang(value: str) -> str:
    code = QUERY_LANGUAGES.get((value or "").strip().lower())
    if not code:
        raise HTTPException(400, "unsupported language (see /api/config)")
    return code


def _query_place(value: str) -> str:
    place = (value or "all").strip().lower()
    if place not in voice_llm.PLACES:
        raise HTTPException(400, "unsupported place (see /api/config)")
    return place


AVATARS = {"kannan", "devar", "meena", "kamala"}


def _query_avatar(value: str) -> str:
    avatar = (value or "kannan").strip().lower()
    if avatar not in AVATARS:
        raise HTTPException(400, "unsupported guide (see /api/config)")
    return avatar


@app.post("/api/stt")
async def stt(audio: UploadFile = File(...),
              language: str = Form("en-IN")) -> dict[str, Any]:
    """Voice query clip -> transcript via Gnani STT (Prisma v3)."""
    _query_lang(language)
    if not SPEECH.configured:
        raise HTTPException(503, "speech-to-text: key not set")
    blob = await audio.read()
    if not blob:
        raise HTTPException(400, "empty audio clip")
    try:
        transcript = (await SPEECH.transcribe(blob)).strip()
    except SpeechError as e:
        raise HTTPException(502, f"speech-to-text unavailable: {e}")
    if not transcript:
        raise HTTPException(422, "could not hear any speech in that clip")
    return {"transcript": transcript}


@app.post("/api/ask")
async def ask(photo: UploadFile = File(...), query: str = Form(...),
              language: str = Form("en-IN"), place: str = Form("all"),
              avatar: str = Form("kannan")) -> dict[str, Any]:
    """Photo + voice query -> model answer (image + Info.md context) + TTS.

    Without an LLM key the answer is a labeled local draft from Info.md;
    without a Gnani key the audio field reports stubbed and the text stands.
    The avatar picks the guide persona's TTS voice.
    """
    lang = _query_lang(language)
    site = _query_place(place)
    guide = _query_avatar(avatar)
    query = (query or "").strip()
    if not query:
        raise HTTPException(400, "query text is empty")
    blob = await photo.read()
    if not blob:
        raise HTTPException(400, "empty photo upload")
    if len(blob) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "photo too large")
    try:
        voice_llm.shrink_for_vision(blob)  # validates decodable image early
    except Exception:
        raise HTTPException(400, "not a decodable image")
    if voice_llm.configured():
        try:
            ans = await voice_llm.ask_model(blob, query, lang, site)
        except voice_llm.LLMError as e:
            print(f"[vots] ask failed: model unavailable: {e}", flush=True)
            raise HTTPException(502, f"model unavailable: {e}")
    else:
        ans = voice_llm.local_draft(query, lang, site)
    return {"query": query, "answer": ans["text"], "source": ans["source"],
            "language": lang, "place": site, "model": ans.get("model"),
            "avatar": guide,
            "note_ref": ans.get("note_ref"), "detail": ans.get("detail"),
            "audio": audio_payload(ans["text"], lang, guide)}


SUPPORTED_LANGUAGES = ["ta", "bn", "en-IN", "te", "gu", "hi", "ml", "kn",
                       "mr", "pa"]


@app.get("/api/config")
def config() -> dict[str, Any]:
    """Key state as booleans only, plus languages and models.

    Never leaks secret values (NFR-015); the UI shows "key not set" for
    features whose key is missing while the rest keeps working (FR-016).
    """
    return {
        "keys": {"gnani": bool(os.environ.get("GNANI_API_KEY")),
                 "llm": bool(os.environ.get("LLM_API_KEY"))},
        "languages": SUPPORTED_LANGUAGES,
        "language_names": {c: voice_llm.LANG_NAMES[c]
                           for c in SUPPORTED_LANGUAGES},
        "places": voice_llm.PLACES,
        "models": {"ocr": RECOGNIZER.name,
                   "llm": os.environ.get("LLM_MODEL", "muse-ember-1.0"),
                   "tts": TTS_MODEL},
    }


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "threshold": str(THRESHOLD),
            "recognizer": RECOGNIZER.name,
            "voice": "configured" if SPEECH.configured else "unconfigured"}


CLIENT = ROOT / "client"


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(CLIENT / "index.html")


@app.get("/sw.js", include_in_schema=False)
def sw() -> FileResponse:
    return FileResponse(CLIENT / "sw.js")


app.mount("/static", StaticFiles(directory=CLIENT), name="static")

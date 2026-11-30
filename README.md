# Voice of the Stone — MVP

A web app that lets a visitor photograph a temple inscription, ask about
it by voice, and hear an honest spoken answer. This MVP covers the
**voice-query flow**: language buttons, photo upload or live capture, a
"Speak your query" dialog with the Stone Keeper cartoon (hearing →
thinking → speaking), model answers grounded in the curated wall notes,
Gnani speech in and out, and a history drawer with replay.

## Run locally

```sh
docker compose up
```

No `.env` needed: the main screen serves on http://127.0.0.1:8000 and
key-dependent features degrade honestly ("key not set" banners, typed
questions, local wall-note drafts). Check phone/tablet/PC layouts
with Chrome DevTools resolution switching.

Local dev without Docker (Windows):

```powershell
.\env\Scripts\python.exe -m pip install -r server/requirements.txt
.\env\Scripts\python.exe -m pip install -r server/requirements-test.txt
.\env\Scripts\python.exe -m pytest server/tests
# Tamil data in env/tessdata/ is auto-detected; set TESSDATA_PREFIX only
# if yours lives elsewhere.
.\env\Scripts\python.exe -m uvicorn app:app --app-dir server
```

## The flow

1. **Language** — tap Tamil or Indian English.
2. **Capture** — Photo Upload (file picker) or Capture Live (camera
   preview, capture one frame).
3. **Speak your query** — one modal for the whole turn: cartoon listens
   while "Tap and Speak" becomes "Tap to Send" (pulsing resonance + live
   mic level), the clip goes to Gnani STT, then the cartoon thinks while
   the backend answers. Typing works as a fallback, and when mic or STT
   is unavailable.
4. **Answer** — photo + transcribed query + `data/Info.md` wall notes go
   to the model, which answers only what was asked (an age question gets
   one dated line; "explain this stone" gets the whole story). The text
   shows on screen and Gnani TTS speaks it sentence by sentence while the
   cartoon speaks; pause/end stops the cartoon too.
5. **History** — every turn (photo thumbnail, query, answer, audio) is
   kept in a drawer with Open and Replay, persisted in localStorage.

## Voice and model setup

Copy `.env.example` to `.env` and set keys (local only, never
committed). On Render, set them in the dashboard under Environment.

- `GNANI_API_KEY` — hearing (Prisma STT) and speech (Timbre v2.5 TTS).
  Without it the app takes typed questions and answers in text.
- `LLM_API_KEY` + `LLM_BASE_URL` — OpenAI-compatible chat completions
  with image input (default model `muse-ember-1.0`, swappable). Without
  them answers are labeled local drafts retrieval-built from `Info.md`.
- Voices default to Asmita (Tamil) and Devika (English) — override with
  `VOTS_VOICE_TA` / `VOTS_VOICE_EN` after playground auditions.

Verified live against Gnani: TTS returns real WAV per sentence, and STT
transcribes that speech back correctly (see `notes/implementation-log.md`).

## Deploy (Render)

Push this repo; `render.yaml` builds and starts the single web service
(API + static client). Threshold is set via `VOTS_MVP_THRESHOLD` (default 0.6,
provisional until calibration).

## Map

- `client/` — PWA shell (vanilla JS, no build step): language screen,
  capture choice, live preview, query modal with cartoon states, answer
  card, history drawer, "key not set" banners from `/api/config`;
  `assets/` holds the served header image.
- `server/` — FastAPI: `POST /api/stt` (Gnani transcript),
  `POST /api/ask` (photo + query + `Info.md` → model answer + TTS
  sentences), `llm.py` adapter with labeled keyless fallback,
  `speech.py` (Gnani STT/TTS), `ocr.py` (Tesseract reader kept for the
  legacy session path and tests). Legacy session endpoints
  (`/api/sessions/...`, Reading Report, demo corpus) remain and stay
  covered by tests, but the UI no longer drives them.
- `data/` — canonical Q&A context: `Info.md` wall notes + Wall 1–5
  photos; plus the raw Hultzsch OCR and the 8-entry `mvp/` slice.
- `docs/` — `srs.md`, `design.md`, `tasks.md` (read in that order),
  plus `archive/` with the superseded v0.1 plan and spec.
- `scripts/ocr/` — numbered Tesseract training pipeline (inspect →
  extract → segment → label → split → train → eval CER).
- `scripts/smoke_voice.py` — live Gnani check (one TTS + STT round trip).
- `eval/` — test manifest (unlocked) + calibration/hardening checklist.
- `notes/implementation-log.md` — running build log.
- `Dockerfile`, `docker-compose.yml`, `render.yaml` — one container,
  one port; docs, scripts, and raw data stay out of the image.

## Status (voice-query MVP, SRS v0.2 aligned)

- Working: keyless start, language → capture → voice-query → spoken
  answer, query-scoped model answers over `Info.md`, cartoon hearing /
  thinking / speaking states synced to recording, backend, and audio,
  typed-question fallback, history with replay, 39 tests passing.
- Honest limits: without an LLM key, answers are local `Info.md` drafts
  (labeled); wall-note coverage is 5 walls, so uncovered questions get
  an explicit "I don't have notes" answer rather than a guess; camera
  capture is one still frame, not stitching (R3).

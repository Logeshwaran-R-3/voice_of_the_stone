"""Voice-query flow tests: /api/stt, /api/ask, and the Info.md fallback.

Run from the repo root:  pytest server/tests
"""
import asyncio
import io
import sys

from fastapi.testclient import TestClient
from PIL import Image

try:
    from server.app import app
except ModuleNotFoundError:  # pytest launched from inside server/
    from app import app  # noqa

# The exact module object serving requests (never a second copy of it).
appmod = sys.modules.get("server.app") or sys.modules["app"]
voicemod = sys.modules.get("server.llm") or sys.modules["llm"]

client = TestClient(app)


def make_png():
    img = Image.new("RGB", (120, 40), "white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def unkeyed_llm(monkeypatch):
    monkeypatch.setattr(voicemod, "configured", lambda: False)


class FakeSpeech:
    configured = True
    heard = "what does this stone say"
    fail = False
    last_voice = None

    async def transcribe(self, wav):
        if FakeSpeech.fail:
            from speech import SpeechError
            raise SpeechError("down")
        return FakeSpeech.heard

    async def synthesize(self, text, language, voice=None):
        FakeSpeech.last_voice = voice
        if FakeSpeech.fail:
            from speech import SpeechError
            raise SpeechError("down")
        return b"RIFF" + text.encode("utf-8")[:8]


# ---- /api/stt ----

def test_stt_returns_transcript(monkeypatch):
    monkeypatch.setattr(appmod, "SPEECH", FakeSpeech())
    FakeSpeech.heard = "tell me the age of this script"
    FakeSpeech.fail = False
    r = client.post("/api/stt", data={"language": "en-IN"},
                    files={"audio": ("query.wav", b"wav-bytes")})
    assert r.status_code == 200, r.text
    assert r.json()["transcript"] == "tell me the age of this script"


def test_stt_keyless_is_503(monkeypatch):
    class Unkeyed:
        configured = False
    monkeypatch.setattr(appmod, "SPEECH", Unkeyed())
    r = client.post("/api/stt", data={"language": "ta"},
                    files={"audio": ("query.wav", b"wav-bytes")})
    assert r.status_code == 503


def test_stt_silent_clip_is_422(monkeypatch):
    monkeypatch.setattr(appmod, "SPEECH", FakeSpeech())
    FakeSpeech.heard = "   "
    FakeSpeech.fail = False
    try:
        r = client.post("/api/stt", data={"language": "en-IN"},
                        files={"audio": ("query.wav", b"wav-bytes")})
        assert r.status_code == 422
    finally:
        FakeSpeech.heard = "what does this stone say"


def test_stt_rejects_bad_language(monkeypatch):
    monkeypatch.setattr(appmod, "SPEECH", FakeSpeech())
    r = client.post("/api/stt", data={"language": "klingon"},
                    files={"audio": ("query.wav", b"wav-bytes")})
    assert r.status_code == 400


# ---- /api/ask (local Info.md draft) ----

def test_ask_age_question_scoped_to_age(monkeypatch):
    unkeyed_llm(monkeypatch)
    monkeypatch.setattr(appmod, "SPEECH", FakeSpeech())
    FakeSpeech.fail = False
    r = client.post("/api/ask",
                    data={"query": "Tell me the age of this script",
                          "language": "english"},
                    files={"photo": ("wall.jpg", make_png())})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "local-draft"
    assert body["query"] == "Tell me the age of this script"
    # Narrow question -> short dated answer, not the whole wall note.
    assert len(body["answer"]) < 200
    assert "century" in body["answer"].lower() or "ce" in body["answer"].lower()


def test_ask_explain_question_gives_full_note(monkeypatch):
    unkeyed_llm(monkeypatch)
    monkeypatch.setattr(appmod, "SPEECH", FakeSpeech())
    FakeSpeech.fail = False
    r = client.post("/api/ask",
                    data={"query": "I have a wall inscription in front of me, "
                                   "can you explain it to me?",
                          "language": "ta"},
                    files={"photo": ("wall.jpg", make_png())})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["language"] == "ta"
    assert len(body["answer"]) > 200  # full explanation, not one line


def test_ask_audio_ready_and_served(monkeypatch):
    unkeyed_llm(monkeypatch)
    monkeypatch.setattr(appmod, "SPEECH", FakeSpeech())
    FakeSpeech.fail = False
    r = client.post("/api/ask",
                    data={"query": "what does this stone say?",
                          "language": "en-IN"},
                    files={"photo": ("wall.jpg", make_png())})
    audio = r.json()["audio"]
    assert audio["status"] == "ready"
    assert audio["sentences"]
    first = client.get(audio["sentences"][0]["url"])
    assert first.status_code == 200
    assert first.headers["content-type"] == "audio/wav"


def test_ask_without_speech_key_stays_stubbed(monkeypatch):
    unkeyed_llm(monkeypatch)

    class Unkeyed:
        configured = False

    monkeypatch.setattr(appmod, "SPEECH", Unkeyed())
    r = client.post("/api/ask",
                    data={"query": "what does this stone say?",
                          "language": "en-IN"},
                    files={"photo": ("wall.jpg", make_png())})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["audio"]["status"] == "stubbed"
    assert body["answer"]  # text still stands


def test_ask_model_path_used_when_configured(monkeypatch):
    async def fake_ask(photo, query, language, place="all"):
        return {"text": f"Model heard: {query}", "source": "llm",
                "model": "test-model"}

    monkeypatch.setattr(voicemod, "configured", lambda: True)
    monkeypatch.setattr(voicemod, "ask_model", fake_ask)
    monkeypatch.setattr(appmod, "SPEECH", FakeSpeech())
    r = client.post("/api/ask",
                    data={"query": "how old is it?", "language": "en-IN"},
                    files={"photo": ("wall.jpg", make_png())})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "llm"
    assert body["model"] == "test-model"


def test_ask_rejects_garbage_and_empty(monkeypatch):
    unkeyed_llm(monkeypatch)
    r = client.post("/api/ask",
                    data={"query": "what is this?", "language": "en-IN"},
                    files={"photo": ("wall.jpg", b"fake-bytes")})
    assert r.status_code == 400
    r = client.post("/api/ask", data={"query": "   ", "language": "en-IN"},
                    files={"photo": ("wall.jpg", make_png())})
    assert r.status_code == 400
    r = client.post("/api/ask", data={"query": "hi", "language": "xx"},
                    files={"photo": ("wall.jpg", make_png())})
    assert r.status_code == 400
    r = client.post("/api/ask", data={"query": "hi", "language": "en-IN",
                                      "place": "atlantis"},
                    files={"photo": ("wall.jpg", make_png())})
    assert r.status_code == 400


def test_ask_accepts_all_ten_languages(monkeypatch):
    unkeyed_llm(monkeypatch)
    monkeypatch.setattr(appmod, "SPEECH", FakeSpeech())
    FakeSpeech.fail = False
    for code in ["ta", "bn", "en-IN", "te", "gu", "hi", "ml", "kn",
                 "mr", "pa"]:
        r = client.post("/api/ask",
                        data={"query": "what does this stone say?",
                              "language": code},
                        files={"photo": ("wall.jpg", make_png())})
        assert r.status_code == 200, (code, r.text)
        assert r.json()["language"] == code


def test_ask_place_prefers_site_notes(monkeypatch):
    unkeyed_llm(monkeypatch)
    monkeypatch.setattr(appmod, "SPEECH", FakeSpeech())
    FakeSpeech.fail = False
    r = client.post("/api/ask",
                    data={"query": "explain this wall inscription",
                          "language": "en-IN", "place": "mangulam"},
                    files={"photo": ("wall.jpg", make_png())})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["place"] == "mangulam"
    assert body["note_ref"] == "Wall 5"  # the only Mangulam note


def test_ask_model_path_gets_place_and_language(monkeypatch):
    seen = {}

    async def fake_ask(photo, query, language, place="all"):
        seen.update(language=language, place=place)
        return {"text": "ok", "source": "llm", "model": "test-model"}

    monkeypatch.setattr(voicemod, "configured", lambda: True)
    monkeypatch.setattr(voicemod, "ask_model", fake_ask)
    monkeypatch.setattr(appmod, "SPEECH", FakeSpeech())
    r = client.post("/api/ask",
                    data={"query": "how old is it?", "language": "hindi",
                          "place": "thanjavur"},
                    files={"photo": ("wall.jpg", make_png())})
    assert r.status_code == 200, r.text
    assert seen == {"language": "hi", "place": "thanjavur"}


def test_config_lists_languages_and_places():
    body = client.get("/api/config").json()
    assert body["languages"] == ["ta", "bn", "en-IN", "te", "gu", "hi",
                                 "ml", "kn", "mr", "pa"]
    assert body["language_names"]["hi"] == "Hindi"
    assert body["places"] == {"all": "All sites", "thanjavur": "Thanjavur",
                              "kanchipuram": "Kanchipuram",
                              "mangulam": "Mangulam"}


# ---- Info.md parsing ----

def test_wall_notes_parse():
    rows = voicemod.load_wall_notes()
    assert len(rows) == 5
    assert all(r["image"] and r["info"] for r in rows)
    assert rows[0]["image"] == "Wall 1"


# ---- guide persona -> TTS voice ----

def _ask_with_avatar(monkeypatch, **data):
    async def fake_ask(photo, query, language, place="all"):
        return {"text": "A stone tale. It stands still.", "source": "llm",
                "model": "test-model"}

    monkeypatch.setattr(voicemod, "configured", lambda: True)
    monkeypatch.setattr(voicemod, "ask_model", fake_ask)
    monkeypatch.setattr(appmod, "SPEECH", FakeSpeech())
    FakeSpeech.fail = False
    FakeSpeech.last_voice = None
    body = {"query": "what does this stone say?", "language": "en-IN"}
    body.update(data)
    return client.post("/api/ask", data=body,
                       files={"photo": ("wall.jpg", make_png())})


def test_ask_avatar_selects_persona_voice(monkeypatch):
    r = _ask_with_avatar(monkeypatch, avatar="meena")
    assert r.status_code == 200, r.text
    assert r.json()["avatar"] == "meena"
    url = r.json()["audio"]["sentences"][0]["url"]
    g = client.get(url)
    assert g.status_code == 200
    assert FakeSpeech.last_voice == "Swathi"


def test_ask_default_avatar_voice(monkeypatch):
    r = _ask_with_avatar(monkeypatch)
    assert r.status_code == 200, r.text
    assert r.json()["avatar"] == "kannan"
    url = r.json()["audio"]["sentences"][0]["url"]
    assert client.get(url).status_code == 200
    assert FakeSpeech.last_voice == "Mahendra"


def test_ask_bad_avatar_400(monkeypatch):
    r = _ask_with_avatar(monkeypatch, avatar="gandalf")
    assert r.status_code == 400


# ---- complete answers: strict-length retry + sentence trim ----

def test_trim_to_sentence_keeps_complete():
    assert voicemod._trim_to_sentence("One tale. Two tales.") == \
        "One tale. Two tales."
    assert voicemod._trim_to_sentence('He said "come."') == 'He said "come."'


def test_trim_to_sentence_cuts_fragment():
    assert voicemod._trim_to_sentence("One complete tale. Trails off witho") == \
        "One complete tale."


def test_trim_to_sentence_skips_abbreviations():
    text = "Met Mr. Raja yesterday morning"
    assert voicemod._trim_to_sentence(text) == text  # no boundary: kept whole


def test_ask_model_retries_with_strict_length(monkeypatch):
    calls = []

    async def fake_chat(payload):
        calls.append(payload)
        if len(calls) == 1:
            return ("A long tale that trails off witho", "length")
        return ("A short complete tale.", "stop")

    monkeypatch.setattr(voicemod, "_chat", fake_chat)
    ans = asyncio.run(
        voicemod.ask_model(make_png(), "Tell me.", "en-IN", "all"))
    assert ans["text"] == "A short complete tale."
    assert len(calls) == 2
    first = calls[0]["messages"][1]["content"][0]["text"]
    second = calls[1]["messages"][1]["content"][0]["text"]
    assert "Strict length" not in first
    assert "Strict length" in second


def test_ask_model_trims_when_retry_truncates(monkeypatch):
    calls = []

    async def fake_chat(payload):
        calls.append(payload)
        return ("First done. Second trails of", "length")

    monkeypatch.setattr(voicemod, "_chat", fake_chat)
    ans = asyncio.run(
        voicemod.ask_model(make_png(), "Tell me.", "en-IN", "all"))
    assert ans["text"] == "First done."
    assert len(calls) == 2  # exactly one retry, then the safe trim

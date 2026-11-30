"""Gnani speech service: Timbre TTS + Prisma STT over raw HTTP.

Docs: https://docs.gnani.ai (TTS: timbre-v2.5, STT: prisma-v3.0).
The API key comes only from the GNANI_API_KEY environment variable and is
never logged, returned, or committed. Without it the service reports
unconfigured and callers fall back to text-only behavior.
"""
from __future__ import annotations

import os

import httpx

BASE = os.environ.get("GNANI_BASE_URL", "https://api.vachana.ai")
TTS_MODEL = os.environ.get("VOTS_TTS_MODEL", "timbre-v3.0")
# Default voices: first-listed Timbre v2.5 voice per language (Gnani voice
# catalog); swap via env after playground auditions. v2.5 names only.
# Used only when VOTS_TTS_MODEL pins synthesis back to timbre-v2.5.
VOICES = {"ta": os.environ.get("VOTS_VOICE_TA", "Asmita"),
          "bn": os.environ.get("VOTS_VOICE_BN", "Kirra"),
          "en-IN": os.environ.get("VOTS_VOICE_EN", "Devika"),
          "te": os.environ.get("VOTS_VOICE_TE", "Suhana"),
          "gu": os.environ.get("VOTS_VOICE_GU", "Falak"),
          "hi": os.environ.get("VOTS_VOICE_HI", "Nalini"),
          "ml": os.environ.get("VOTS_VOICE_ML", "Reshma"),
          "kn": os.environ.get("VOTS_VOICE_KN", "Saanvi"),
          "mr": os.environ.get("VOTS_VOICE_MR", "Zahira"),
          "pa": os.environ.get("VOTS_VOICE_PA", "Mehuli")}
# Guide personas: Timbre v3.0 voices speak all 10 languages, so one voice
# per guide holds across every language. Tuned by gender and persona from
# the Gnani voice catalog; swap via env after listening auditions.
PERSONA_VOICES = {
    "kannan": os.environ.get("VOTS_VOICE_KANNAN", "Mahendra"),
    "devar": os.environ.get("VOTS_VOICE_DEVAR", "Vinod"),
    "meena": os.environ.get("VOTS_VOICE_MEENA", "Swathi"),
    "kamala": os.environ.get("VOTS_VOICE_KAMALA", "Rajni"),
}
LANG = {"ta": "ta-IN", "bn": "bn-IN", "en-IN": "en-IN", "te": "te-IN",
        "gu": "gu-IN", "hi": "hi-IN", "ml": "ml-IN", "kn": "kn-IN",
        "mr": "mr-IN", "pa": "pa-IN"}
TIMEOUT = 20.0


def voice_for(persona: str, language: str) -> str:
    """Voice name for a guide persona (v3) or language default (v2.5)."""
    if TTS_MODEL.startswith("timbre-v3"):
        return PERSONA_VOICES.get(persona, PERSONA_VOICES["kannan"])
    return VOICES[language]


class SpeechError(Exception):
    pass


class Speech:
    def __init__(self, key: str | None = None):
        self.key = key if key is not None else os.environ.get("GNANI_API_KEY", "")
        self.configured = bool(self.key)

    async def synthesize(self, text: str, language: str,
                         voice: str | None = None) -> bytes:
        """One sentence (or short paragraph) -> WAV bytes. Raises SpeechError.

        voice: explicit Timbre voice name (persona-picked by callers);
        without it the default guide's voice is used.
        """
        if not self.configured:
            raise SpeechError("TTS not configured (GNANI_API_KEY missing)")
        body = {"text": text,
                "voice": voice or voice_for("kannan", language),
                "model": TTS_MODEL, "language": LANG[language], "speed": 1.0,
                "audio_config": {"sample_rate": 22050, "num_channels": 1,
                                 "sample_width": 2, "encoding": "linear_pcm",
                                 "container": "wav"}}
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT) as c:
                r = await c.post(f"{BASE}/api/v1/tts/inference",
                                 headers={"X-API-Key-ID": self.key}, json=body)
        except httpx.HTTPError as e:
            raise SpeechError(f"TTS request failed: {e}") from e
        if r.status_code != 200:
            raise SpeechError(f"TTS {r.status_code}: {r.text[:200]}")
        return r.content

    async def transcribe(self, wav: bytes) -> str:
        """5s onboarding clip -> Latin-script transcript ('' if no speech)."""
        if not self.configured:
            raise SpeechError("STT not configured (GNANI_API_KEY missing)")
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT) as c:
                r = await c.post(
                    f"{BASE}/stt/v3", headers={"X-API-Key-ID": self.key},
                    files={"audio_file": ("clip.wav", wav, "audio/wav")},
                    data={"model": "prisma-v3.0", "format": "transliterate"})
        except httpx.HTTPError as e:
            raise SpeechError(f"STT request failed: {e}") from e
        if r.status_code != 200:
            raise SpeechError(f"STT {r.status_code}: {r.text[:200]}")
        return r.json().get("transcript", "") or ""

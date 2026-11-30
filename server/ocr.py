"""Reading pipeline: preprocess, line split, placeholder OCR (SRS FR-006/007/010).

T-003 uses stock Tamil Tesseract as the placeholder reader behind the
Recognizer interface; fine-tuning (T-007) swaps the traineddata, and
calibration (T-010) sets the thresholds. Until then every cutoff here is
provisional and every report is labeled "machine reading, unverified".

Line segmentation is delegated to Tesseract's layout analysis (PSM 6) and
consumed per line from TSV output; per-word confidence marks doubtful words
with `?` (a word-level approximation of FR-010's character marking until
calibration lands).
"""
from __future__ import annotations

import io
import os
import shutil
from pathlib import Path
from typing import Any

import pytesseract
from PIL import Image, ImageOps

# Provisional until the first calibration run sets them (T-010).
READ_MIN_SCORE = float(os.environ.get("VOTS_MVP_THRESHOLD", "0.6"))
WORD_DOUBT_CONF = 40.0  # words below this get a "?" suffix
UPSCALE_MAX_DIM = 1600  # images smaller than this are doubled for OCR
LANG = "tam"


class InvalidImageError(ValueError):
    """Uploaded bytes are not a decodable image."""


class Recognizer:
    """Interface real adapters implement. read() returns a reading dict."""

    name = "base"

    def read(self, image: bytes, filename: str) -> dict[str, Any]:
        raise NotImplementedError


class StubRecognizer(Recognizer):
    """Deterministic canned reading. Provenance is labeled stub, never real."""

    name = "stub-0.1"

    def read(self, image: bytes, filename: str) -> dict[str, Any]:
        del image, filename
        return {
            "reader": self.name,
            "scope": {"label": "in-scope", "confidence": 0.62},
            "lines": [
                {"text": "[canned] svasti sri ... rajendra-chola ...", "score": 0.81},
                {"text": "[canned] ... 104 kasu ... chandesvaradeva ...", "score": 0.77},
                {"text": "[canned] ... tanjavur ...", "score": 0.66},
                {"text": "", "score": 0.12},
            ],
        }


def preprocess_image(image: bytes) -> Image.Image:
    """EXIF orientation, grayscale, contrast stretch, small-image upscale."""
    try:
        img = Image.open(io.BytesIO(image))
    except Exception as e:
        raise InvalidImageError(f"not a decodable image: {e}") from e
    img = ImageOps.exif_transpose(img).convert("L")
    img = ImageOps.autocontrast(img)
    if max(img.size) < UPSCALE_MAX_DIM:
        img = img.resize((img.width * 2, img.height * 2), Image.LANCZOS)
    return img


def _conf(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def tsv_to_lines(tsv: dict[str, list]) -> list[dict[str, Any]]:
    """Group pytesseract TSV rows (level 5 = word) into lines by line key."""
    words: dict[tuple[int, int, int, int], list[tuple[str, float]]] = {}
    order: list[tuple[int, int, int, int]] = []

    def key_at(i: int) -> tuple[int, int, int, int]:
        return (int(tsv["page_num"][i]), int(tsv["block_num"][i]),
                int(tsv["par_num"][i]), int(tsv["line_num"][i]))

    n = len(tsv["text"])
    for i in range(n):
        if int(tsv["level"][i]) != 4:  # line row: registers empty lines too
            continue
        key = key_at(i)
        if key not in words:
            words[key] = []
            order.append(key)
    for i in range(n):
        if int(tsv["level"][i]) != 5:  # word row
            continue
        text = str(tsv["text"][i]).strip()
        if not text:
            continue
        key = key_at(i)
        if key not in words:
            words[key] = []
            order.append(key)
        words[key].append((text, _conf(tsv["conf"][i])))
    lines = []
    for key in sorted(order):
        scored = words[key]
        if not scored:
            lines.append({"text": "", "score": 0.0})
            continue
        marked = [w if c >= WORD_DOUBT_CONF else f"{w}?" for w, c in scored]
        mean = sum(c for _, c in scored) / len(scored) / 100.0
        lines.append({"text": " ".join(marked), "score": round(mean, 3)})
    return lines


class TesseractRecognizer(Recognizer):
    """Stock Tamil Tesseract placeholder (SRS FR-007's stand-in for T-003)."""

    name = "tesseract-stock-tam"

    def read(self, image: bytes, filename: str) -> dict[str, Any]:
        del filename
        img = preprocess_image(image)
        tsv = pytesseract.image_to_data(img, lang=LANG, config="--psm 6",
                                        output_type=pytesseract.Output.DICT)
        lines = tsv_to_lines(tsv)
        scored = [ln["score"] for ln in lines if ln["text"]]
        if scored:
            scope = {"label": "in-scope", "confidence": round(max(scored), 3)}
        else:
            scope = {"label": "no-text", "confidence": 1.0}
        return {"reader": self.name, "scope": scope, "lines": lines}


def tesseract_available() -> bool:
    """True when the binary is on PATH and Tamil data resolves."""
    if not shutil.which("tesseract"):
        return False
    try:
        return LANG in pytesseract.get_languages()
    except Exception:
        return False


def ensure_local_tessdata(search_root: str | Path) -> bool:
    """Point TESSDATA_PREFIX at repo-local dev Tamil data if it helps.

    Local-dev convenience only: when the system Tesseract lacks `tam`
    but the (git-ignored) dev copy exists under <root>/env/tessdata,
    set the prefix so the real reader just works. Never overrides an
    explicit TESSDATA_PREFIX, and a no-op when Tamil already resolves
    (e.g. inside the container). Returns True when tam resolves after.
    """
    if os.environ.get("TESSDATA_PREFIX"):
        return tesseract_available()
    if tesseract_available():
        return True
    candidate = Path(search_root) / "env" / "tessdata" / "tam.traineddata"
    if candidate.is_file():
        os.environ["TESSDATA_PREFIX"] = str(candidate.parent)
        return tesseract_available()
    return False

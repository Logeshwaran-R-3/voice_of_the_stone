"""OCR placeholder tests: stock Tamil Tesseract -> Reading Report contract.

SRS: FR-006 (preprocess + line split), FR-009 (report with coverage + label),
FR-010 (read/unsure/unreadable statuses, `?` for unclear characters).
Tesseract itself is mocked; one live-smoke check runs outside pytest.
"""
import io
import os

import pytest
from PIL import Image

from ocr import (
    InvalidImageError,
    StubRecognizer,
    TesseractRecognizer,
    preprocess_image,
)

try:
    from server.app import build_report
except ModuleNotFoundError:  # pytest launched from inside server/
    from app import build_report  # noqa


def make_png(width=120, height=40):
    img = Image.new("RGB", (width, height), "white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def make_tsv(lines):
    """Build a pytesseract OUTPUT.DICT-shaped dict from [[(word, conf)]].

    Empty inner list = a line row with no words (unreadable line).
    """
    d = {"level": [], "page_num": [], "block_num": [], "par_num": [],
         "line_num": [], "word_num": [], "text": [], "conf": []}
    for li, words in enumerate(lines, 1):
        if not words:
            d["level"].append(4)
            d["page_num"].append(1)
            d["block_num"].append(1)
            d["par_num"].append(1)
            d["line_num"].append(li)
            d["word_num"].append(0)
            d["text"].append("")
            d["conf"].append(-1)
            continue
        for wi, (word, conf) in enumerate(words, 1):
            d["level"].append(5)
            d["page_num"].append(1)
            d["block_num"].append(1)
            d["par_num"].append(1)
            d["line_num"].append(li)
            d["word_num"].append(wi)
            d["text"].append(word)
            d["conf"].append(conf)
    return d


def test_preprocess_upscales_small_image_to_grayscale():
    out = preprocess_image(make_png(120, 40))
    assert out.mode == "L"
    assert out.size == (240, 80)


def test_preprocess_leaves_large_image_dimensions():
    out = preprocess_image(make_png(2000, 1000))
    assert out.mode == "L"
    assert out.size == (2000, 1000)


def test_statuses_and_question_marks_from_confidence(monkeypatch):
    import ocr as ocrmod

    tsv = make_tsv([
        [("svasti", 90), ("sri", 85)],      # confident -> read
        [("rajendra", 80), ("chol", 20)],   # one doubtful word -> unsure + ?
        [],                                 # no words -> unreadable
    ])
    monkeypatch.setattr(ocrmod.pytesseract, "image_to_data",
                        lambda *a, **k: tsv)
    reading = TesseractRecognizer().read(make_png(), "wall.jpg")
    assert reading["reader"] == "tesseract-stock-tam"
    assert reading["scope"]["label"] == "in-scope"
    texts = [ln["text"] for ln in reading["lines"]]
    assert texts[0] == "svasti sri"
    assert texts[1] == "rajendra chol?"
    assert texts[2] == ""
    report = build_report("s1", reading)
    assert [ln.status for ln in report.lines] == ["read", "unsure", "unreadable"]
    assert report.coverage == {"read": 1, "unsure": 1, "unreadable": 1,
                               "total": 3}


def test_report_carries_srs_label_and_model_note(monkeypatch):
    import ocr as ocrmod

    monkeypatch.setattr(ocrmod.pytesseract, "image_to_data",
                        lambda *a, **k: make_tsv([[("a", 95)]]))
    reading = TesseractRecognizer().read(make_png(), "wall.jpg")
    report = build_report("s1", reading)
    assert report.label == "machine reading, unverified"
    assert report.model_versions["recognizer"] == "tesseract-stock-tam"
    assert "uncalibrated" in report.accuracy_note


def test_empty_page_is_no_text(monkeypatch):
    import ocr as ocrmod

    monkeypatch.setattr(ocrmod.pytesseract, "image_to_data",
                        lambda *a, **k: make_tsv([[], []]))
    reading = TesseractRecognizer().read(make_png(), "wall.jpg")
    assert reading["scope"]["label"] == "no-text"
    report = build_report("s1", reading)
    assert report.coverage == {"read": 0, "unsure": 0, "unreadable": 2,
                               "total": 2}


def test_garbage_bytes_rejected():
    with pytest.raises(InvalidImageError):
        TesseractRecognizer().read(b"not-an-image", "wall.jpg")


def test_stub_labels_provenance():
    reading = StubRecognizer().read(b"whatever", "wall.jpg")
    assert reading["reader"] == "stub-0.1"
    report = build_report("s1", reading)
    assert report.label == "machine reading, unverified"
    assert "canned" in report.accuracy_note


def test_ensure_local_tessdata_uses_dev_copy(monkeypatch, tmp_path):
    import ocr as ocrmod

    monkeypatch.delenv("TESSDATA_PREFIX", raising=False)
    dev = tmp_path / "env" / "tessdata"
    dev.mkdir(parents=True)
    (dev / "tam.traineddata").write_bytes(b"fake-data")
    calls = iter([False, True])
    monkeypatch.setattr(ocrmod, "tesseract_available", lambda: next(calls))
    assert ocrmod.ensure_local_tessdata(tmp_path) is True
    assert os.environ["TESSDATA_PREFIX"] == str(dev)


def test_ensure_local_tessdata_respects_explicit_prefix(monkeypatch, tmp_path):
    import ocr as ocrmod

    monkeypatch.setenv("TESSDATA_PREFIX", "explicit")
    monkeypatch.setattr(ocrmod, "tesseract_available", lambda: False)
    assert ocrmod.ensure_local_tessdata(tmp_path) is False
    assert os.environ["TESSDATA_PREFIX"] == "explicit"


def test_ensure_local_tessdata_noop_when_available(monkeypatch, tmp_path):
    import ocr as ocrmod

    monkeypatch.delenv("TESSDATA_PREFIX", raising=False)
    monkeypatch.setattr(ocrmod, "tesseract_available", lambda: True)
    assert ocrmod.ensure_local_tessdata(tmp_path) is True
    assert "TESSDATA_PREFIX" not in os.environ

"""Key-guard tests: /api/config reports key state; client carries no keys.

SRS: FR-016 (keyless start, "key not set" features), NFR-015 (keys only in
server env, never in the browser bundle).
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from fastapi.testclient import TestClient

try:
    from server.app import app
except ModuleNotFoundError:  # pytest launched from inside server/
    from app import app  # noqa

client = TestClient(app)
ROOT = Path(__file__).resolve().parent.parent.parent


def test_config_reports_key_state_as_booleans(monkeypatch):
    monkeypatch.delenv("GNANI_API_KEY", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    r = client.get("/api/config")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["keys"] == {"gnani": False, "llm": False}
    assert "ta" in body["languages"] and "en-IN" in body["languages"]
    assert set(body["models"]) >= {"ocr", "llm", "tts"}


def test_config_never_leaks_key_values(monkeypatch):
    monkeypatch.setenv("GNANI_API_KEY", "gnani-secret-xyz-123")
    monkeypatch.setenv("LLM_API_KEY", "llm-secret-xyz-123")
    r = client.get("/api/config")
    assert r.status_code == 200, r.text
    assert r.json()["keys"] == {"gnani": True, "llm": True}
    assert "xyz-123" not in r.text


def _dotenv_has_llm_keys():
    env_file = ROOT / ".env"
    if not env_file.exists():
        return False
    text = env_file.read_text(encoding="utf-8")
    return "LLM_API_KEY" in text and "LLM_BASE_URL" in text


def test_dotenv_keys_take_effect_on_fresh_import():
    """Regression: .env must load before llm/speech freeze their key state.

    A fresh interpreter with no key variables in the real environment must
    still come up LLM-configured from the repo .env. Skipped where no .env
    with keys exists (CI keeps no secrets on disk).
    """
    if not _dotenv_has_llm_keys():
        pytest.skip("no .env with LLM keys here")
    env = {k: v for k, v in os.environ.items()
           if k not in {"LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL",
                        "GNANI_API_KEY", "GNANI_BASE_URL"}}
    code = ("import sys; sys.path.insert(0, 'server');"
            "import app, llm;"
            "print('configured' if llm.configured() else 'unconfigured');"
            "print('model', llm.MODEL)")
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True,
                          text=True, cwd=ROOT, env=env, timeout=120)
    assert proc.returncode == 0, proc.stderr[-500:]
    assert proc.stdout.splitlines()[0] == "configured", proc.stdout
    assert "muse-ember-1.0" in proc.stdout, proc.stdout


def test_client_bundle_contains_no_key_references():
    hits = []
    for path in sorted((ROOT / "client").glob("*")):
        if path.suffix not in {".html", ".js", ".css", ".webmanifest"}:
            continue
        text = path.read_text(encoding="utf-8")
        for marker in ("API_KEY", "X-API-Key", "api_key"):
            if marker in text:
                hits.append(f"{path.name}: {marker}")
    assert hits == []

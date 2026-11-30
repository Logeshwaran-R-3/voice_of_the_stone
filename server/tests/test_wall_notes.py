"""Wall-note privacy: data/Info.md is backend-only fuel for answers.

The backend must read it (grounded answers), but it must never ship
inside the client bundle, be served over HTTP, or leak into API payloads.

Run from the repo root:  pytest server/tests
"""
from fastapi.testclient import TestClient

try:
    from server.app import app
except ModuleNotFoundError:  # pytest launched from inside server/
    from app import app  # noqa

try:
    from server.llm import INFO_PATH, load_wall_notes
except ModuleNotFoundError:
    from llm import INFO_PATH, load_wall_notes  # noqa

client = TestClient(app)
MARKER = "Inscriptions of wall and Information"


def test_backend_loads_wall_notes():
    rows = load_wall_notes()
    assert len(rows) == 5
    assert all({"n", "image", "info"} <= set(r) for r in rows)


def test_wall_notes_live_outside_the_client_bundle():
    assert "client" not in INFO_PATH.parts
    client_copy = INFO_PATH.parent.parent / "client" / "Info.md"
    assert not client_copy.exists()


def test_info_md_not_served_over_http():
    for path in ("/data/Info.md", "/static/Info.md", "/Info.md",
                 "/static/../data/Info.md"):
        r = client.get(path)
        assert r.status_code == 404, path
        assert MARKER not in r.text


def test_api_payloads_do_not_leak_wall_notes():
    r = client.get("/api/config")
    assert r.status_code == 200
    assert MARKER not in r.text

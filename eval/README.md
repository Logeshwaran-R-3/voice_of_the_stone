# Eval (MVP)

## What exists
- `test_manifest.json`: the 8 demo entries with expected behavior (6 full-story,
  2 hard cases that must show partial flags, never filled gaps). Covers the
  legacy session path, which stays in the server and stays tested.
- `server/tests/test_api.py`: contract tests for the legacy state machine,
  report schema, threshold gating, and claim tags.
- `server/tests/test_ask.py`: contract tests for the live voice-query flow —
  `/api/stt` transcripts and fallbacks, `/api/ask` answer scoping (age
  question short and dated, explanation question full), TTS sentence URLs,
  keyless fallbacks, and `Info.md` parsing (5 rows).
- Run with `pytest server/tests` (39 tests) on any machine with Python.
  Note: the dev sandbox blocks TestClient sockets, so the suite runs
  unsandboxed there.

## What is provisional
- Threshold `0.6` (`VOTS_MVP_THRESHOLD` on Render) is a placeholder for the
  legacy path. The first calibration run on real photos sets the real
  value (`docs/archive/initial-design-plan.md` §12).
- The photo set is hotlinked to Wikimedia Commons. Before locking the test set,
  vendor the 8 binaries, record SHA-256 hashes here, and freeze expected
  reports per photo.
- The voice-query path has no accuracy harness yet: model answers are
  grounded in `Info.md` by prompt rule, not yet audited against a
  question set. That audit is the next eval task.

## Locking checklist (before any release claim)
1. Vendor photos; record hashes in the manifest; set `locked: true`.
2. Calibrate line scores on held-out real photos; set the threshold.
3. Freeze one expected Reading Report per test photo; diff on every run.
4. Native-speaker review for Tamil; flip the language flag only then.
5. Freeze a spoken question set with expected answers; audit model
   output for invented names, numbers, or dates before release.

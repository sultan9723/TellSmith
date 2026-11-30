# Testing and evaluations

## Test layers

- Unit/provider mapping: `services/api/tests/test_text_analysis.py` and agent
  provider configuration tests; providers are mocked.
- API integration/authorization: `services/api/tests`, PostgreSQL-backed,
  including tenant isolation, approval, task, identity, idempotency, and
  analysis-run behavior.
- Worker behavior: claim competition, retry exhaustion, non-retryable errors,
  cancellation races, and lease recovery are covered in
  `test_live_delivery.py`; process-level restart and concurrent HTTP coverage is
  in `test_analysis_processes.py`.
- Browser: `apps/web/e2e/live.spec.ts` uses synthetic Chromium media and real
  LiveKit; the voice scenario is explicitly skipped unless enabled.
- Browser MVP: `npm.cmd run e2e:mvp` runs an isolated-schema fake-provider flow;
  it retains a trace and verifies text-to-handoff behavior without joining
  LiveKit or asserting Groq quality.
- Offline evaluation: `services/api/evaluation/text_analysis_dataset.json` and
  `run_text_analysis_eval.py`; no network/provider call.
- Live provider evaluation: opt-in only with
  `--live --allow-live-groq`; it is not part of normal tests.

## Commands

```powershell
cd services/api; $env:PYTHONPATH='.'; pytest -q; ruff check app; python -m alembic check
cd apps/web; npm.cmd run lint; npm.cmd run typecheck; npm.cmd run build
cd apps/web; npm.cmd run e2e:list; npm.cmd run e2e
cd services/api; $env:PYTHONPATH='.'; python evaluation/run_text_analysis_eval.py
```

## Evidence rules and gaps

Record command, date, commit/worktree state, and whether the result is mocked,
offline, browser, process-recovery, or live-provider evidence. Do not present a
historical sprint evidence table as a current pass. Current gaps include clean
Windows real-media teardown, physical media quality, local voice model
performance, live Groq quality, and spoken-AI acceptance.

Metrics in offline evaluation are counts of expected findings/evidence validity;
model confidence is not correctness. Human review remains required for model
quality and unsupported extra findings.

# Scope extraction v2

Scope runs use the existing durable worker and provider client. The worker selects
the scope prompt from trusted run_kind. Generic text analysis retains its contract.
Requirements declare trigger, condition, action, or field_mapping and resolve
verbatim evidence in the stored batch. This validates structure and quotations;
model semantic quality requires a separate live evaluation.

Questions must contain a specific verbatim quote in quotation marks. Materialization
rejects generic meta questions, unresolved/absent quotes, and questions beyond the
three-question budget. Each rejection records a scope.extraction.rejected event
with run ID, candidate index, and reason, without source text. Replaying a persisted
rejection does not emit another event. Existing saved items are unchanged.

From services/api using the existing virtual environment:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_scope_buildability.py -q
.\.venv\Scripts\python.exe -m evaluation.run_text_analysis_eval
.\.venv\Scripts\python.exe -m pytest -q
```

scope_buildability.json is the versioned synthetic dataset. Its tests exercise
materialization with fixture provider output, including deliberately bad questions.
They do not establish live model quality. The existing offline text evaluator
reports dataset inventory only, not accuracy.

Restart the existing API and durable worker through the normal startup procedure
to load the changes. No migration or dependency is required.

## Verification — 2026-12-01

- Existing services/api/.venv Python used from an isolated worktree after another
  process switched the shared checkout during testing.
- Scope buildability, scope panel, evidence resolution, and text analysis tests:
  52 passed. Synthetic LiveKit key/secret values supplied for token-only fixtures.
- Full pytest: 180 passed, 1 failed (215 seconds). The existing
  test_bound_engineer_build_requires_locked_selection_and_deduplicates fails at
  its media join setup with a missing participant_id, before extraction/build
  assertions. This test does not mock its media call.
- Offline text evaluation command completed: nine fixture cases enumerated;
  this command only inventories the dataset and does not calculate accuracy.
- Ruff app check: 74 findings; existing import/timezone and other lint debt.
  The 15 live_routes findings also exist in the starting commit.
- Alembic check blocked: local database references 0024_scope_item_approved,
  unavailable in this branch. No migration or database reset was performed.
- Diff whitespace check passed. Live provider, browser, and frontend checks were
  not run for this backend-only change; no live extraction quality claim is made.

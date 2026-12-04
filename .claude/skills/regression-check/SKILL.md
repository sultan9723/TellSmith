# TellSmith regression-check

## Trigger

Run this skill after every feature, bug fix, or refactor and before reporting
the work as done. It is the shared regression procedure for Codex and Claude
Code.

## Procedure

1. Read `AGENTS.md`, inspect the current branch and working tree, and review
   the complete diff for scope, secrets, authorization, tenant isolation,
   migrations, and data-safety issues.
2. Run the backend checks from `services/api`:

   ```powershell
   $env:PYTHONPATH='.'
   .\.venv\Scripts\python.exe -m pytest -q
   .\.venv\Scripts\python.exe -m ruff check app
   .\.venv\Scripts\python.exe -m alembic check
   ```

3. Run the frontend checks from `apps/web`:

   ```powershell
   npm.cmd run lint
   npm.cmd run typecheck
   npm.cmd run build
   npm.cmd run test:unit
   npm.cmd run e2e:regression
   ```

   The regression runner starts the test-only API and web harnesses on ports
   8011 and 3011, runs `npm run e2e`, and stops only the processes it owns.
4. Run focused tests for the changed behavior in addition to the full checks.
   Do not substitute a mock, fixture, schema check, or historical result for
   a required runtime or browser check.
5. Run `git diff --check` and inspect the final diff again. Preserve logs,
   traces, screenshots, and other diagnostics from failures.

## Reporting

Report each command, pass/fail/skip result, and the actual pass and fail
counts. For every failure include its test name and first error line. Clearly
separate unit, integration, fixture, browser, process-recovery, and live
provider evidence. State prerequisites or unavailable checks explicitly.

## Completion rule

A feature is **not done** when any required check fails, is silently skipped,
or is replaced by weaker evidence. Fix the failure or report the work as
incomplete with the exact blocker. Never expose credentials, read or print
`.env`, touch ACDS on port 8000, reset migrations or volumes, or claim live
provider behavior without exercising it.

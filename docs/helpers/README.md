# Immediate synthetic transcript submission

This helper posts eight synthetic sentences immediately. It does not reproduce
meeting timing, create scope items manually, lock scope, or submit a build.
The configured scope-extraction provider and durable worker process the lines.

Use `-Scenario priority` for the separate Customer Support Portal demo. It
submits stable IDs `lead-priority-demo-01` through `lead-priority-demo-08` and
explicitly requires name, email, region, and priority. This is still synthetic
conversation input; it does not copy records from the Real n8n Acceptance org.

```powershell
.\docs\helpers\submit-lead-demo.ps1 -SessionId <LIVE_SESSION_UUID> -Scenario priority
```

## Choose the target session in the existing UI

1. Sign in at `http://localhost:3000` and open the project's **Open live meeting**.
2. Select the new session in **Meeting** (or click **Start meeting** if it does not exist).
3. Copy the entire **Invitation link** field below the selector. It looks like
   `http://localhost:3000/workspace/live/PROJECT_UUID?session=SESSION_UUID`.
   The live-session ID is the value after `?session=`. The path contains the
   project ID. The helper accepts either the whole invitation link or the session UUID.
4. In **Live scope**, enter `engineer-demo` in **External engineer participant ID**
   (placeholder: **Meeting participant ID**) and click **Bind me as engineer**.
   If already bound to your account, leave the binding unchanged; the helper reads it.
   No LiveKit connection is required.

## Submit

From normal Windows PowerShell, with API and durable worker running:

```powershell
cd C:\Users\DELL\Documents\TellSmith
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\docs\helpers\submit-lead-demo.ps1
```

The helper defaults to the updated normal-browser API on
`http://127.0.0.1:8012/api/v1`. If you are using the standard documented API
port instead, pass `-ApiBaseUrl http://127.0.0.1:8001/api/v1` explicitly.

`RemoteSigned` applies only to that child PowerShell process; it does not change
the machine/user execution policy. If organizational policy forbids scripts,
stop rather than changing policy. The helper prompts for the invitation link,
email, and hidden password. Use the same account bound in the browser.
It uses the normal `/auth/login` cookie and returned `csrf_token`, with
`Origin: http://localhost:3000` and `X-CSRF-Token` on writes. Temporary plaintext
password/login-body variables are removed in `finally` immediately after login;
this is variable cleanup, not a guarantee of managed-memory zeroization.
It logs out its separate API session afterward, leaving browser login intact.

The sentences in [lead-demo-transcript.json](lead-demo-transcript.json) each
occupy one JSON string on one physical line. No line joining or hyphen splitting
is performed. IDs `lead-demo-v2-01` through `lead-demo-v2-08` are stable per
session. Reruns skip matching persisted lines, preserving their timestamps;
conflicting text/speaker IDs stop the helper. Partial submissions can be rerun.
Timestamps record submission time; they are not invented meeting timestamps.

## Prepare one proposed solution item for human review

Wait for automatic extraction and the three-second panel refresh. In **Proposed**,
find the item whose **Evidence** quotes:

> I propose a synthetic lead-validation and routing solution using an inbound POST webhook and the isolated mock CRM.

This is source line `lead-demo-v2-02`. Titles are model-generated and can vary.
If several proposed items cite that sentence, use the one describing the overall
solution. Click **Edit**, set its title to **Synthetic lead routing solution**,
and keep **Scope label** set to **Proposed**. Preserve its original evidence.
If no such proposed item appears, extraction has not established this step;
inspect its failure/retry state instead of treating questions or artifacts as scope.
**Analyze with Groq** and **Add draft** belong to the separate artifact workflow.

Copy the complete configuration with:

```powershell
Get-Content -LiteralPath C:\Users\DELL\Documents\TellSmith\docs\helpers\lead-demo-configuration.json -Raw | Set-Clipboard
```

Paste it into that item's **Structured build configuration (JSON)**, replacing
that item's previous configuration, review it, then click **Save edit**.
Attach this full configuration only to this overall solution item. Leave other
proposals unchanged; do not copy the full configuration into each of them.
The configuration includes the endpoint, required fields, mappings, NA route,
unsupported-region rejection, 202/receipt requirement, 503/201 failures, and
explicit synthetic acceptance checks. Every configuration evidence excerpt is
an exact sentence from the submitted transcript and names its stable line ID.

Stop here, before **Lock scope**, **Select for build**, or **Build and test**.
Review all related constraints before subsequently selecting items yourself.

## Verification boundary

The samples passed `TranscriptLineInput`, `ScopeItemUpdateInput`,
`locked_scope_spec` (including evidence coverage), and local `n8n_workflow`
generation. Configuration is a dictionary in the API schema; the build
validators perform additional checks. HTTP 202 receipt acceptance is enforced
by the existing exporter, rather than by a newly configurable status field.
This helper does not validate live Groq extraction quality or execute n8n.

## Paced live-scope replay

`replay-live-scope.ps1` submits a six-line, speaker-labeled replay over a
three-minute timeline by default (`20` seconds between submissions). It is
still synthetic API input, not Zoom/Meet capture. The second sentence contains
two local revisions; only its finalized text is submitted, so the first stored
row is immutable evidence. The later client line, `Skip Slack, email her
instead.`, is submitted after the Slack proposal and exercises withdrawal.

```powershell
Set-Location C:\Users\DELL\Documents\TellSmith
.\docs\helpers\replay-live-scope.ps1 -SessionId <LIVE_SESSION_UUID>
```

Use `-IntervalSeconds 0` for a quick smoke run or retain `20` for the full
three-minute pacing. The helper refuses to overwrite an existing line when its
stable ID has different speaker/text, and it never locks scope or starts a
build. Keep the Live workspace open to observe the existing three-second panel
polling and measure ingestion-to-visible latency. Speech recognition,
provider transport, and real Zoom/Meet timing remain unverified.

The helper was exercised with mocked HTTP responses in Windows PowerShell:
eight first-run submissions, zero replay submissions, invitation-link parsing,
CSRF headers, plaintext-variable cleanup, and helper-session logout passed.
This did not submit transcript data to the running application. That check
also caught and fixed Windows PowerShell's nested JSON-array enumeration.

## Explicit failed-build retry

[retry-build.ps1](retry-build.ps1) uses the normal login/CSRF API to request
one retry of a failed agent build. It does not create a new build. Unlike the
transcript helper, executing this script **queues work**. Run it only after
the single worker has loaded the retry patch with agent mode enabled and
provider quota is available. No retry was dispatched while implementing it.

```powershell
Set-Location C:\Users\DELL\Documents\TellSmith
.\docs\helpers\retry-build.ps1 -BuildId d405d5fc-5123-407a-93c8-bf32910124b9 -ExpectedAttempt 1
```

The backend rejects duplicate/concurrent requests, stale/cancelled scope and
unreconciled prior dispatch. Keep ExpectedAttempt tied to the failed attempt
you reviewed; do not increment it to bypass a rejection. The worker verifies
the saved workflow and execution state before dispatch and retains original
failure/MCP history. See [recovery details](../locked-scope-verification.md#retry-boundary-and-next-operator-action).

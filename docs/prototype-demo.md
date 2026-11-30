# TellSmith three-minute prototype demo

This demonstration shows the bounded discovery-to-automation workflow. All
inputs are synthetic and the CRM is a disposable mock service. It is not a
production integration.

## Start TellSmith

Use separate PowerShell terminals from the repository root:

```powershell
docker compose -f infrastructure/database/docker-compose.yml up -d db

cd services/api
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m alembic upgrade head
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8001
```

In another API terminal, start the durable text-analysis worker:

```powershell
cd services/api
$env:PYTHONPATH='.'
python -m app.analysis_worker
```

In a third terminal:

```powershell
cd apps/web
npm.cmd run dev
```

Open `http://localhost:3000`. LiveKit is not required for this text-first
demo; leave voice disabled. Provider secrets remain in
`services/api/.env` and are never entered in the browser.

## Three-minute walkthrough

1. Register, create an organization and project, start a meeting, and keep
   voice disabled. In **Discover**, paste this synthetic discovery note:

   ```text
   Inbound lead arrives by webhook. Validate name, email, and region. Route NA leads to north-america and update the mock CRM. Record failures.
   ```

2. Click **Analyze with Groq**. Review the structured automation
   specification: webhook trigger, required fields, NA routing, mock CRM
   action, field mappings, HTTP 202 acceptance, and failure behavior.
   Resolve any displayed clarification questions before continuing.

3. Save the proposed requirement, open it from the artifact list, and click
   **Approve artifact** as the organization owner/admin. Approval is explicit;
   it does not execute code or start a worker.

4. In the approved artifact's **Deliver automation** section, click
   **Export n8n workflow JSON** to inspect the credential-free export. Click
   **Download n8n JSON** to download the same JSON object shown in the
   preview. The filename contains the artifact ID and the export retains its
   `approved_spec_hash` metadata.

5. The **Run controlled mock execution** button is TellSmith’s own
   deterministic simulation. It does not execute the n8n JSON. Demonstrate
   it with:

   ```json
   {"name":"Ada Lovelace","email":"ada@example.com","region":"NA"}
   ```

   Then show missing-email and downstream-failure behavior:

   ```json
   {"name":"Ada Lovelace","region":"NA"}
   {"name":"Ada Lovelace","email":"ada@example.com","region":"NA","simulate_crm_failure":true}
   ```

## Manual n8n runtime evidence

Actual n8n execution is separate from TellSmith simulation. The user-observed
validation used the isolated instance at `http://127.0.0.1:5688`, workflow
`9EQvAX8gQKDNcsmB`, artifact
`1de8ea59-ad30-4f10-bf35-5816e05ae1df`, and approved specification hash
`f4b96bbbe3696165c7e52d54710f8132a076f9a272f6f536da4f908972c29ed4`.

The five manual payload cases and observed outcomes were:

1. Valid NA lead - HTTP 202, mapped CRM payload, receipt
   `mock-crm-04523ea71897`.
2. Missing email - validation failure, no CRM request.
3. Unsupported EU region - routing rejection, no CRM request.
4. Downstream service failure - visible execution failure.
5. Unexpected HTTP 201 - rejected because this specification requires
   exactly HTTP 202.

This is the recorded n8n runtime evidence, not proof that a newly generated
export has been executed. Execution IDs and a separate export JSON hash were
not supplied and are intentionally not invented. See
[n8n-runtime-validation.md](n8n-runtime-validation.md) for prior execution
records and the evidence boundary.

If the isolated validation environment must be started again, use the
dedicated project and fresh-volume command below; do not reset the existing
5687 instance or its evidence:

```powershell
docker --context desktop-linux compose -f infrastructure/n8n-validation-fresh.compose.yml -p tellsmith-n8n-validation-fresh up -d --build
```

The fresh instance is bound to `http://127.0.0.1:5688`. Create its owner
account interactively at `/setup` before importing a workflow.

## Reproducible browser proof

The deterministic MVP harness avoids LiveKit and live Groq calls:

```powershell
cd apps/web
npm.cmd run e2e:mvp
```

It owns isolated API/web processes, uses the test-only fixture provider, and
verifies analysis, persistence, approval, task handoff, export preview,
download behavior, and controlled simulation. A harness pass is not live
n8n execution evidence.

## Remaining limitations

- Synthetic notes and mock CRM only; no customer data or real CRM calls.
- n8n export is credential-free and bounded to this lead-routing scenario.
- Manual n8n evidence is user-observed and separate from TellSmith's
  simulation; execution IDs/export hash are unavailable in the repository
  record.
- No workflow publishing, deployment, rollback, billing, or production
  operations are implemented.
- Voice AI, transcription, and LiveKit media are outside this demo path.
- Human approval remains owner/admin-only; reviewer/client approval is planned.

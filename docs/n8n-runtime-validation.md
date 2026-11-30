# n8n runtime validation

Status: runtime executed successfully for the three lead-routing cases
(2026-11-23). The isolated environment remains running for evidence review.

## Export revision validation (2026-11-23)

TellSmith produced a fresh export from a newly created, explicitly approved
synthetic artifact (artifact `e51c7ab6-9f71-4137-a43d-f476b073f0a8`). The
approved specification hash is
`8b26fb6cbf5aad6cd0ca0b17f3de6846bb13f527dc1e978adace5f8aad090682` and the
canonical compact workflow JSON hash is
`4e580d241ccc2e82bbb975178896f76cc2d4dd75389aae44dc654d54088376c2`.
The export contains the resolved `http://mock-crm:8080/v1/updates` endpoint,
the NA route, a fallback rejection branch, and a receipt node that accepts
only status 202.

Runtime execution of this revision is **blocked**, not passed: the isolated
n8n UI is reachable on `http://127.0.0.1:5687` and reports a sign-in page,
while its REST endpoints return 401. This execution environment has no n8n
account session or credentials available, so the exact export could not yet
be imported or triggered. No execution IDs or new receipt evidence are
claimed for this revision. The prior execution IDs below remain evidence for
the older export only.

Smallest unblock action: sign in to the already-running local n8n UI (or
provide a temporary local n8n API session) and import the exact export for
artifact `e51c7ab6-9f71-4137-a43d-f476b073f0a8`; no JSON edits are required.
Then execute the five cases listed in the revision checklist below and
retain the resulting execution IDs and mock-CRM receipts.

The mock CRM now has a test-only `simulate_crm_status: 201` control. It
returns a deterministic non-202 response without recording a receipt, so the
imported revision can prove that a different 2xx is rejected by the capture
node. It is not a production behavior or customer data path.

## User-observed manual validation on the fresh instance

The following results were manually observed by the user against the
separate instance at `http://127.0.0.1:5688` (2026-11-23). No workflow or
stored evidence was changed.

- Imported workflow ID: `9EQvAX8gQKDNcsmB`
- TellSmith artifact ID: `1de8ea59-ad30-4f10-bf35-5816e05ae1df`
- Approved specification hash: `f4b96bbbe3696165c7e52d54710f8132a076f9a272f6f536da4f908972c29ed4`
- Successful mock-CRM receipt: `mock-crm-04523ea71897`
- Outcomes: valid NA lead accepted with HTTP 202; missing email rejected;
  unsupported EU region rejected; downstream service failure surfaced; and
  unexpected HTTP 201 rejected because the specification requires exactly
  HTTP 202.

Execution IDs were not included in the supplied manual evidence and are not
available through the current unauthenticated session (`/rest/executions`
returns 401). They are therefore intentionally not invented here.

The workflow/artifact identity is recorded by the supplied workflow ID,
artifact ID, and approved specification hash. A separate export JSON hash is
not available, so these results are not tied to an export hash. To complete
that linkage, retrieve the imported workflow metadata from the authenticated
n8n instance and compare its TellSmith artifact and approved-spec metadata
with the exact exported JSON; preserve the existing workflow and execution
history while doing so.

### Revision execution checklist

After import, trigger the webhook with these synthetic bodies and record the
n8n execution ID for each:

1. `{ "name": "Ada", "email": "ada@example.com", "region": "NA" }` —
   success, HTTP 202, mapped payload, and one new receipt.
2. `{ "name": "Ada", "region": "NA" }` — validation failure and no new
   receipt.
3. `{ "name": "Ada", "email": "ada@example.com", "region": "APAC" }` —
   unsupported-region rejection and no new receipt.
4. `{ "name": "Ada", "email": "ada@example.com", "region": "NA",
   "simulate_crm_failure": true }` — visible downstream 503 failure.
5. `{ "name": "Ada", "email": "ada@example.com", "region": "NA",
   "simulate_crm_status": 201 }` — receipt capture failure because this
   specification requires exactly HTTP 202, with no receipt recorded.

Compare the mock CRM receipt list before and after each case. Keep these
records separate from TellSmith's controlled simulation events.

The TellSmith export was imported through n8n's local REST interface without
editing the workflow. n8n reported release `n8n@2.48.7` in the served UI
metadata. No existing TellSmith Compose resources were changed.

Observed evidence:

- TellSmith artifact: `6a4d6cc6-998e-45a3-99f9-87700116df70`
- `approved_spec_hash`: `906fad55a64daf6c6d02703286f1bcf8a2293ae4904c1a1cb08a9b38f0553aaf`
- SHA-256 of the exact exported workflow JSON payload used for import
  (canonical compact UTF-8 serialization):
  `d0b2a54266c0f951010832380c2c5c9436965c1e88abbe4144b0f0a3d9d78d61`
- SHA-256 of the raw HTTP export response envelope:
  `0f45e5fe900b6120a3df5967a51de0970052103cebfbd8a573d2361ff723aa97`
- Imported n8n workflow: `ZVRTWDCKZd6JeVI4`
- Valid execution: `6`, success. The webhook returned receipt
  `mock-crm-47bc1db8f12b`, with the routed `north-america` lead payload.
- Missing-email execution: `7`, error at `Validate required fields` with
  `Missing required fields: email`; no CRM request was issued.
- Downstream-failure execution: `8`, error at `Update mock CRM` with
  `Service unavailable - try again later`; it was not reported as success.

The n8n execution records and isolated validation volumes remain available for
inspection. The exported JSON was imported exactly as returned by the endpoint;
the initial failed run exposed a real exporter defect (webhook input is under
`$json.body`), which was fixed in the exporter and re-exported before the
successful execution set above.

## Smallest unblock action

From the repository root, in a normal Windows PowerShell with Docker Desktop
access, start the isolated validation project (do not reuse the TellSmith
database or existing Compose resources):

```powershell
docker --context desktop-linux compose -f infrastructure/n8n-validation.compose.yml -p tellsmith-n8n-validation up -d --build
```

The image tag should be pinned to the version actually used and recorded in
the evidence. The current official documentation lists stable n8n `2.48.7`
and recommends Docker Compose for self-hosting; see [n8n Docker installation](https://docs.n8n.io/deploy/host-n8n/install-options/install-with-docker.md).
The command above intentionally uses a disposable container and no persistent
volume.

n8n is then bound only to `127.0.0.1:5687`; the mock CRM is not published to
the host. Inside the Compose network, the approved specification must name the
service URL `http://mock-crm:8080/v1/updates`. Container loopback is never used
to reach the other service.

Then provide either temporary local access to the running n8n UI/API or run the
following validation steps in that PowerShell session:

1. Start TellSmith on `8001`, create the lead-routing specification with the
   explicit `http://mock-crm:8080/v1/updates` destination, approve it, and call
   the authenticated export endpoint. Save the exact JSON and its
   `meta.approved_spec_hash`; never edit the JSON after approval.
2. Open `http://127.0.0.1:5687`, import that exact JSON, and record the n8n
   version and imported workflow metadata.
3. Trigger the imported webhook with a valid lead. Record the n8n execution ID,
   output, and the mock CRM receipt.
4. Trigger it with a missing email. Confirm the validation node fails, then
   inspect receipts from the mock service without publishing it:
   `docker --context desktop-linux compose -f infrastructure/n8n-validation.compose.yml -p tellsmith-n8n-validation exec mock-crm python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8080/v1/receipts').read().decode())"`.
   Confirm no new CRM write.
5. Trigger it with `simulate_crm_failure: true`. Confirm the HTTP Request node
   reports the deterministic 503 and record the failed execution ID.
6. Compare the imported workflow metadata/hash with the saved export. Keep
   these n8n execution records separate from TellSmith's `tellsmith-mock`
   simulation events.

The repository now includes a deliberately test-only mock CRM fixture. It
captures synthetic receipts in memory, returns deterministic 202 responses,
and returns a deterministic 503 for `simulate_crm_failure: true`. Its receipt
endpoint is available only inside the validation network at
`http://mock-crm:8080/v1/receipts`; it has no customer data or credentials.

Official execution history is recorded in n8n's Executions view; failed runs
can be retried with the original workflow. See [n8n execution history](https://docs.n8n.io/build/understand-workflows/understand-executions/view-all-executions.md).

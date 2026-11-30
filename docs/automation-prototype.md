# Automation prototype

The demonstrable vertical slice is deliberately bounded:

```mermaid
flowchart LR
  N[Discovery notes] --> G[Groq / test-only fixture]
  G --> S[Validated automation_spec]
  S --> A[Proposed artifact]
  A -->|owner/admin approval| E[n8n JSON export]
  A -->|owner/admin execution| X[TellSmith controlled executor]
  X --> M[Mock CRM boundary]
  X --> V[Persisted execution evidence]
```

The supported specification contract contains a webhook trigger, required lead
fields, field mappings, routing rules expressed either as legacy `{region, queue}`
objects or as the reviewable `condition`/`action` grammar (for example
`region == "NA"` → `route to north-america`), a POST action, a system endpoint,
and failure behavior. The exporter resolves the action's system name to that
system's URL and adds an explicit rejection branch for unsupported regions.
The HTTP Request node accepts normal 2xx responses, returns the full response,
and the receipt node requires status 202 plus a receipt ID before the webhook
can report success. A 503 remains a failed n8n execution.
Export is blocked until the artifact is approved and no required details remain.

The n8n export follows n8n's JSON workflow shape and contains no credentials;
it is marked experimental and unverified in n8n. n8n itself is not installed or
reachable in this environment, so the export is not claimed to have been
imported or run by n8n.

The controlled executor and the export both consume the same approved artifact
`automation_spec`, and the API records an `approved_spec_hash` in both export
metadata and execution evidence. The executor does **not** execute the
generated n8n JSON. It is a separate deterministic simulation of the reviewed
steps: validate required fields before contact, select a supported region route,
map the configured fields, create a synthetic HTTP-202 receipt, and persist the
result as a session event. Missing fields, unsupported regions, and simulated
downstream failure are exposed as failed evidence, not success. Approval of the
string-rule contract also requires evidence for both the supported route and the
unsupported-region rejection behavior; existing approved snapshots are not
rewritten.

Synthetic notes, mock CRM data, and test-only provider output must remain
clearly labeled and must never be treated as customer integration evidence.

## Generated application preview

After a successful locked-scope build, TellSmith deterministically materializes
the approved lead-routing specification into three credential-free files
(`index.html`, `app.js`, and `styles.css`). The files are persisted with the
build's scope/workflow hashes and served through an authenticated, allowlisted
API route inside the Working preview panel. This is a generated, runnable
synthetic lead-intake app—not a fixed mockup and not a deployed customer app.
Submitting the form calls the existing persisted n8n/mock-CRM preview path,
so route, execution status, and receipt evidence can be reopened after reload.
An engineer may record a change request for review; it does not regenerate,
approve, deploy, or contact a real CRM. Preview serving and execution are
blocked when the build is incomplete, outdated, or its workflow identity no
longer reconciles.

Generated app versions are immutable. A client/member change request remains
open until the bound engineer explicitly applies it. The first supported
change is adding a `company` or `priority` lead field; it creates a new app
version with a new app hash and preserves the prior version and request
provenance. Unsupported requests are rejected. The n8n workflow/build snapshot
is not silently changed by this preview-only change; any workflow behavior
change still requires a new locked build.

## Locked-scope build path

The live workspace now supports an engineer-only build request over an
explicit selection of locked scope items. Each selected item carries an
engineer-authored structured configuration; incomplete or contradictory
configuration is rejected before a build is queued. The build stores an
immutable scope snapshot and `scope_hash`, then uses the existing durable
worker to generate the supported lead-validation/routing workflow and run
the five synthetic cases. Workflow and execution status are separate from
the expected test verdict, and historical results remain available if the
scope later becomes outdated.

The server-side n8n adapter uses the documented `X-N8N-API-KEY` header and
does not automate browser cookies or account setup. Set `N8N_BASE_URL` and
`N8N_API_KEY` only in `services/api/.env`; the key is never sent to the web
client. The target isolated instance is the manually validated instance on
port 5688. Fixture and TellSmith simulation tests remain separate from n8n
runtime evidence; see [n8n-runtime-validation.md](n8n-runtime-validation.md)
for the bounded lead-routing execution record.

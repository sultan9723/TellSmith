# Decisions, risks, and roadmap

## Recorded decisions

- [ADR-0001](adr/0001-livekit-native-workspace.md): LiveKit handles media;
  FastAPI remains authorization/durable-state authority. This is a proposed
  deviation because Baseline v1.1 source documents are absent.
- Argon2id plus database-backed opaque sessions and CSRF are implemented.
- PostgreSQL is the durable business store; migrations are additive.
- Groq text analysis and LiveKit voice are separate paths.
- AI can propose but never approve, execute code, or claim verification.
- Local development voice mode is configurable and fails closed when assets or
  providers are unavailable.

Rationale not directly recorded in code is inferred and requires confirmation.

## Risks and defects

- No baseline v1.1 PRD/SRS/OpenAPI/AsyncAPI/security/authorization package is
  present; current traceability IDs are proposed, not approved IDs.
- API text submission still executes one bounded run inline for compatibility;
  the standalone worker supports durable recovery. Queue-only submission is not
  implemented.
- Artifact bodies do not persist a text-analysis run ID.
- Existing duplicate approved artifacts are preserved; future exact retry saves
  are idempotent.
- LiveKit token revocation/webhook reconciliation is incomplete.
- No public-production rate limiting, MFA, SSO, backup drill, or deployment path.

## Traceability

| Existing ID | Intended behavior | Current implementation/test evidence |
| --- | --- | --- |
| S2-LIVE-01 | Authorized project member joins room | `live_routes.py`; LiveKit integration tests and E2E scenario |
| S2-LIVE-02 | LiveKit credentials stay server-side | token/config code; token tests; no browser secret configuration |
| S2-LIVE-03 | Human approval required | artifact approval endpoint and authorization tests |
| S2-AI-01 | AI is read-only facilitator | agent tool boundary and provider/config tests |

These IDs come from `docs/sprint2-traceability.md` and are not approved
Baseline IDs.

## Priority roadmap

1. Establish CI with PostgreSQL, migrations, backend/frontend checks, and test
   artifacts.
2. Make text analysis enqueue-only and exercise process interruption/restart.
3. Add immutable analysis-run IDs to artifact provenance and formal artifact
   revision/supersession.
4. Resolve LiveKit webhook/token-revocation and browser teardown behavior.
5. Verify Linux cloud/local spoken AI with bounded audio/provider evidence.
6. Add repository verification ingestion, preview/deployment, client approval,
   and designated reviewer workflow.

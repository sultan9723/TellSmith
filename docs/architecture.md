# System architecture

## Current architecture

```mermaid
flowchart LR
  Browser[Next.js browser] -->|HttpOnly session + CSRF| API[FastAPI business API]
  Browser -->|short-lived token| LK[LiveKit media server]
  API --> PG[(PostgreSQL)]
  API -->|server dispatch| Agent[Linux LiveKit voice worker]
  Agent -->|authorized context/proposal/status| API
  Agent --> LK
  API --> Groq[Groq text analysis]
  Agent --> Cloud[Deepgram/OpenAI/Cartesia]
  Agent --> Local[Ollama + local inference]
  Browser -->|copy/download only| Handoff[Manual developer/Codex handoff]
```

FastAPI is the authority for authentication, membership, project/session
authorization, token issuance, durable business state, artifact approval, and
task handoff. LiveKit carries media; it is not the tenant or approval system.
PostgreSQL stores durable state. The agent is a separately configured worker
with no code-execution or approval tool.

## Trust boundaries

- Browser receives an opaque HttpOnly session cookie, CSRF token, public LiveKit
  URL, and short-lived participant token; it never receives provider secrets.
- API authenticates sessions, checks organization membership on every scoped
  endpoint, and issues project/session-scoped LiveKit grants.
- PostgreSQL is private durable state; foreign keys and tenant IDs are explicit.
- Voice worker receives server-side credentials and an expiring hashed run
  credential. It retrieves only authorized project context.
- Groq receives submitted text through the server-only API key. Evidence is
  validated against source text before results are accepted.
- Quoted source material is evidence, not executable instructions.

Authentication uses Argon2id password hashes, database-backed opaque sessions,
idle/absolute expiry, and CSRF protection on mutating browser requests.

## Proposed architecture (not implemented)

An enqueue-only analysis API, dedicated queue broker, signed LiveKit webhook
reconciliation, reviewer/client approval states, repository verification
service, and deployment/preview service are future proposals. Do not document
them as current components.

## External dependencies and failure behavior

- PostgreSQL unavailable: readiness fails and durable operations cannot proceed.
- Groq missing/invalid/unavailable: text run records a safe configuration or
  provider failure; there is no silent provider fallback.
- LiveKit unavailable: room join/media fails; API authorization remains the
  source of truth.
- Voice credentials/model unavailable: agent fails closed and reports a scoped
  voice failure; text analysis remains independent.
- Local voice mode requires private Ollama and local-inference endpoints.

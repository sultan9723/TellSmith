# Groq text-to-proposed-requirement flow

The authenticated endpoint `POST /api/v1/live-sessions/{session_id}/text-analysis`
accepts up to 20,000 characters of source text and an optional caller-provided
`source_id`. It requires project/session membership and does not create a LiveKit
agent run. The response separates explicit requirements, decisions, clarification
questions, and suggested acceptance criteria.

Scope exclusions are represented as decisions with `kind: exclusion`, so they cannot
be mistaken for implementation work. Matters described as undecided are moved to
clarification questions unless the source explicitly records a deferral. Negative
constraints remain verbatim in the requirement statement.

The v3 extraction contract gives the model a deterministic catalogue of exact source
segments (`seg-...` IDs). The model may reference IDs only; the API resolves excerpts
server-side from the submitted source, rejects unknown IDs, and still requires the
resolved excerpt to be an exact substring. Saving a result uses the existing artifact endpoint,
records `provenance.source: text_analysis`, keeps status
`proposed`, and is idempotent for the same session, type, title, and requesting user.

## Configuration

Set these only in the server-side file `services/api/.env` (which is gitignored):

```dotenv
GROQ_API_KEY=<your key>
GROQ_MODEL=openai/gpt-oss-120b
```

The key is never accepted from the browser, included in client bundles, or written to
logs. Missing credentials return an explicit configuration error. There is no fallback
to Ollama, OpenAI, or another paid provider. The request is bounded, uses a 20-second
timeout, retries at most once, and handles rate limits and `Retry-After`.

The initial model is configurable and was checked against Groq's current supported
models documentation. A bounded live smoke check on 2026-11-23 completed the
synthetic lead-routing input successfully after the automation object prompt was
made explicit; this is integration evidence, not a quality evaluation. Mocked tests
remain separate and do not stand in for live-provider quality.

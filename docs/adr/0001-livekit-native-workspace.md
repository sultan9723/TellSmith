# ADR-0001: LiveKit native workspace

Use LiveKit for real-time media while FastAPI remains the authority for tenant authorization, room-token issuance, durable lifecycle state, and artifact approval. This is a proposed deviation pending the unavailable Baseline v1.1 architecture and contract documents. Browser clients receive only short-lived room tokens and a public server URL; API, AI, and provider secrets remain server-side.

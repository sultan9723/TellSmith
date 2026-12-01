# Sprint 2.3 real AI engineer evidence

The TellSmith Engineering Baseline v1.1 source documents (PRD, SRS, architecture, OpenAPI, AsyncAPI, authorization matrix, security specification, and approved traceability) are not present locally. This sprint preserves the existing proposed contracts and records that documentation gap rather than inventing baseline requirements.

## SDK compatibility assessment

The checked-in worker declares `livekit-agents>=1.6,<2` plus the existing 1.6-compatible plugins. The Windows host does not have `livekit.agents` installed; the supported runtime is the Linux container. LiveKit Agents documents custom STT/LLM/TTS pipeline nodes, so the local Faster-Whisper/Piper adapters use the stable agent-node boundary while retaining the existing OpenAI-compatible LLM plugin for Ollama. The worker therefore does not depend on an unverified third-party `livekit-plugins-faster-whisper`, Ollama, or Piper package.

## Free local development profile

The worker now supports `AI_PROVIDER_MODE=local`: Ollama supplies an OpenAI-compatible local LLM endpoint, while the private `local-inference` service runs Faster-Whisper and Piper. Silero remains the VAD. Ollama is reachable only on the Compose network; the worker does not publish it or accept a public endpoint by default. Cloud Deepgram/OpenAI/Cartesia remains available with `AI_PROVIDER_MODE=cloud`.

The latest Windows session reported about 1.8 GB free memory and no available `nvidia-smi` GPU. WMI hardware and logical-disk inventory were access-denied, so this is a conservative recommendation rather than a complete hardware profile. Use Ollama `llama3.2:1b`, Faster-Whisper `tiny.en`, and Piper `en_US-lessac-medium` only after freeing memory. A 3B Ollama model or Faster-Whisper `base.en` is likely to cause paging/OOM when Docker, PostgreSQL, LiveKit, and the browser are running together. CPU-only latency will be conversationally slow; a supported GPU or more RAM is recommended for sustained use.

Model downloads are explicit: pull the Ollama model with `ollama pull llama3.2:1b`, place the Piper `.onnx`/`.json` pair under `services/agent/models/`, and allow Faster-Whisper to download its selected model on first start. The Ollama runtime, Faster-Whisper, and Piper code are permissively licensed, but the selected Llama/Piper/Whisper model artifacts have separate model-card licenses that must be reviewed before redistribution.

## Identity and dispatch decisions

- Browser/device identities are generated with secure browser randomness and sent in `X-LiveKit-Device-ID`.
- The API rejects the literal string values `undefined` and `null`; missing headers retain the migration-safe `legacy` connection behavior.
- AI dispatch uses `agent-{agent_run_id}` as its LiveKit participant identity, avoiding collisions with human identities and with other agent runs.
- The server continues to authorize project membership before issuing tokens or dispatching an agent. Provider and LiveKit secrets remain container-only.

## Agent behavior

The existing Linux worker retrieves only its authorized project context, verifies the dispatched room name, uses Deepgram STT, OpenAI LLM, Cartesia TTS, and Silero VAD, and exposes only the `propose_requirement` tool. It reports listening/thinking/speaking/failure state and usage/latency metrics. Proposals remain `proposed`; the worker cannot approve artifacts or execute code.

## Verification

- API: 21 pytest tests pass, including identity collision, invalid device IDs, tenant isolation, dispatch identity, worker authorization, proposal provenance, and idempotent proposal retry behavior.
- Agent configuration: 4 tests pass; missing provider configuration fails closed without printing secret values, and local mode rejects public Ollama endpoints.
- Ruff and Alembic checks pass; migration head is `0008_normalize_legacy_ids`.
- Frontend lint, TypeScript, and production build pass.
- Real LiveKit browser test body passes for two authorized users, media, screen sharing, leave/rejoin, room end, and unauthorized access. Windows Playwright still hangs while tearing down WebRTC resources after assertions; this is not counted as a clean suite exit.
- Spoken provider-backed audio was not exercised because provider credentials are not configured locally. The AI voice acceptance test remains BLOCKED until real credentials and an agent container runtime are available.
- The zero-cost local voice acceptance test is also BLOCKED in this environment: Docker daemon access, Ollama model files, Piper voice files, and Faster-Whisper model files were unavailable. No local spoken success is claimed.
- `docker info` reaches the installed CLI but the server call fails with `permission denied ... npipe:////./pipe/docker_engine`; no image build, container startup, or container-to-service connectivity result is claimed.
- No audio fixture files are checked in, so only adapter/configuration tests were available; no transcription or synthesis fixture run and no live microphone test passed.
- Agent proposal retries are idempotent by session, proposed title, and requesting user; the endpoint returns the existing draft instead of creating a duplicate.

## Container configuration

`infrastructure/agent.compose.yml` now treats the private `.env` file as optional so configuration inspection and fail-closed startup work without creating or exposing secrets. The container still receives LiveKit/API/provider values only through server-side environment variables.

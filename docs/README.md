# TellSmith documentation index

This index is the documentation entry point for the current working tree.
Code and migrations are the implementation authority; tests prove only the
behavior they exercise; product documents describe intent. The dated status
document records what was actually verified.

## Read in this order

1. [Onboarding](onboarding.md) — repository map and first commands.
2. [Product definition](product.md) — users, workflow, scope, and roles.
3. [System architecture](architecture.md) — components, boundaries, and trust.
4. [Data and API design](data-api.md) — entities, migrations, lifecycles, and endpoints.
5. [AI worker](ai-worker.md) — Groq analysis durability and voice-worker boundary.
6. [End-to-end SDLC](sdlc.md) — approval, handoff, and completion evidence.
7. [Operations](operations.md) — Windows setup, configuration, migrations, and recovery.
8. [Testing and evaluation](testing.md) — commands, evidence classes, and gaps.
9. [Decisions and roadmap](roadmap.md) — ADRs, risks, traceability, and next work.
10. [Current status](current-status.md) — dated verification snapshot; never treat it as permanent guidance.

## Existing supporting documents

- [Data-model notes](data-model.md)
- [Groq flow](groq-text-analysis.md)
- [Automation prototype](automation-prototype.md)
- [Prototype demo script](prototype-demo.md)
- [n8n runtime validation](n8n-runtime-validation.md)
- [LiveKit ADR](adr/0001-livekit-native-workspace.md)
- [Competitive research brief](competitive-research-brief.md)
- Sprint evidence: [2.1](sprint2-1-evidence.md), [2.2](sprint2-2-evidence.md), [2.3](sprint2-3-evidence.md)
- [Proposed Sprint 2 traceability](sprint2-traceability.md)

The Sprint evidence files are historical and contain claims that may be older
than the current code. Use `current-status.md` and freshly executed commands
for present-tense evidence.

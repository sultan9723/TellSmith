# End-to-end software-delivery lifecycle

```mermaid
sequenceDiagram
  participant C as Client/member
  participant W as TellSmith workspace
  participant A as FastAPI/PostgreSQL
  participant G as Groq/voice AI
  participant H as Human approver
  participant D as Developer/Codex
  C->>W: explain problem or submit source text
  W->>A: authorized session-scoped analysis
  A->>G: bounded provider request
  G-->>A: requirements, decisions, questions, evidence
  A-->>W: validated result
  W->>A: save proposed artifact
  H->>A: explicit approval
  W->>A: create task from approved requirement
  H->>A: confirm acceptance criteria
  W-->>D: copy/download reviewed Markdown handoff
```

## Current stages and evidence

1. Intake/live conversation: LiveKit session, membership, and events.
2. Clarification: questions in text analysis or voice interaction.
3. Proposal: artifact status `proposed`, exact evidence, provenance.
4. Approval: owner/admin approval event, approver, timestamp.
5. Task creation: immutable requirement snapshot linked to project/artifact.
6. Criteria: authorized human confirmation changes task `draft` → `ready`.
7. Handoff: Markdown preview/copy/download; no execution or deployment.

Each stage requires an API response, durable row, and relevant event/test
evidence. A successful AI analysis is not approval; a ready task is not an
implemented or verified change.

## Planned stages

Repository inspection, implementation, developer test execution, PR review,
deployment, preview validation, verification-result ingestion, and client
acceptance are not connected into a durable product workflow. They remain manual
or planned.

## Change control

There is no supported revision workflow for an approved requirement. Do not edit
an approved artifact in place or silently update a task snapshot. The safe
current procedure is to create a new proposed artifact, obtain approval, and
create a new task; formal supersession/versioning is a roadmap item.

## Handoff completion criteria

A task is handoff-ready only when it is linked to an approved requirement, has a
non-empty approved statement/scope, preserves evidence/provenance, and has
human-confirmed acceptance criteria. Handoff export must include IDs, snapshot
reference, scope, criteria, evidence, and instructions to inspect the target
repository and report files/checks/limitations. Export never marks work done.

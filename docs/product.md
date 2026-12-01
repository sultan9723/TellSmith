# Product definition

## Problem and value

TellSmith helps forward-deployed engineers (FDEs) and go-to-market
(GTM) engineers turn discovery calls into reviewable business-automation
specifications and implementation handoffs.

These engineers translate customer conversations into n8n, Zapier, or
CRM workflows. TellSmith aims to reduce the manual work between
understanding a customer’s needs and delivering an automation.

The product structures requirements, decisions, supporting evidence,
and unanswered questions. Users review the findings, approve scope,
and prepare a bounded implementation task.

The long-term product promise is **From Conversation to Verified Delivery**.

The current implementation supports text analysis, human approval,
and manual developer handoff. It does not yet generate, deploy, or
verify n8n, Zapier, or CRM workflows end to end.

The target market and expected time savings remain product hypotheses
to validate through customer discovery and measured usage.

## Target users

### Primary users

- **Forward-deployed engineer (FDE):** translates customer discovery
  into an implementation that fits the customer’s systems.
- **GTM engineer:** designs and delivers automations across sales,
  marketing, customer operations, and CRM systems.

### Supporting users

- **Client stakeholder:** explains the business problem, clarifies
  requirements, and reviews proposed scope.
- **Automation or delivery lead:** oversees projects, scope, and
  delivery responsibilities.
- **Reviewer:** checks requirements and delivery evidence according
  to the organization’s review process.

These describe customer responsibilities, not application permissions.
Current authorization is documented separately below.

### AI facilitator

The AI facilitator is a system capability, not a target user. It
analyzes submitted material and proposes findings for human review.

It does not independently approve requirements or execute
implementation work in the current workflow.

## Intended product workflow

1. Capture or import discovery-call material.
2. Identify the business objective and affected systems.
3. Extract requirements, decisions, scope exclusions, and open questions.
4. Clarify triggers, actions, conditions, field mappings, exceptions,
   and success criteria.
5. Present an automation specification for human review.
6. Obtain explicit approval of implementation scope.
7. Prepare and implement the approved workflow.
8. Validate the implementation against confirmed acceptance criteria.
9. Obtain any required delivery approval and hand off the result.

This is the intended product lifecycle. The current implementation
covers only the stages described in the following section.

## Current implemented workflow

1. An authenticated user creates or selects an organization and project.
2. An authorized user creates or selects a project-scoped live session.
3. Members may optionally join a LiveKit meeting using server-issued
   participant tokens.
4. An authorized user submits conversation text for Groq analysis.
   Joining the meeting or enabling voice AI is not required.
5. Analysis produces proposed requirements, decisions, supporting
   excerpts, clarification questions, and optional AI-suggested
   acceptance criteria.
6. The user reviews the findings and explicitly saves selected
   requirements or decisions as proposed artifacts.
7. An organization owner or admin reviews and approves an artifact.
8. An approved requirement can become a draft development task.
9. An authorized owner or admin explicitly confirms task acceptance
   criteria.
10. A ready task can be previewed, copied, or downloaded as Markdown
    for manual Local Codex or developer handoff.

Analysis runs retain status and results for later retrieval. A
successful analysis run does not mean its findings are approved or
that implementation work has been completed.

Voice AI and local/cloud voice providers use a separate LiveKit path.
Text analysis does not create a voice-agent run. Live voice acceptance
remains subject to the verification evidence recorded in
[current status](current-status.md).

## Current MVP capabilities

The current implementation includes:

- Authentication and organization membership.
- Projects and tenant authorization.
- LiveKit session and media controls.
- Groq-backed conversation-text analysis.
- Persisted analysis runs, results, and run history.
- Worker retry, cancellation, and recovery mechanisms.
- Exact supporting-excerpt validation.
- Requirements, decisions, exclusions, deferred decisions, and
  clarification findings.
- Explicit saving of proposed artifacts.
- Artifact inspection and owner/admin approval.
- Development tasks created from approved requirements.
- Immutable requirement snapshots.
- Human confirmation of task acceptance criteria.
- Markdown preview, copy, and download for manual developer handoff.
- A bounded inbound-lead automation specification, credential-free n8n-shaped
  export, and controlled synthetic mock-CRM execution evidence.

Implementation does not establish complete runtime verification.
Tested paths, incomplete acceptance checks, and operational limitations
are recorded in [current status](current-status.md) and
[testing](testing.md).

## Product boundaries

The current product:

- Proposes findings for human review.
- Requires an explicit action to save an analysis finding.
- Requires authorized human approval of artifacts.
- Creates implementation tasks only from approved requirements.
- Preserves decisions, exclusions, and deferrals as distinct concepts.
- Requires confirmed task acceptance criteria before handoff.
- Preserves evidence and the approved requirement snapshot.
- Does not treat exporting a task as execution or delivery.
- Does not treat AI-suggested criteria as human-confirmed criteria.

An approved exclusion or deferred decision is not authorization to
implement the excluded or deferred work.

Matching an evidence excerpt to submitted text verifies its presence,
not the correctness or completeness of the model’s interpretation.

## Not yet implemented and open scope decisions

### Automation delivery

The following are not established end-to-end product capabilities:

- Automatic discovery-call transcript ingestion.
- A durable first-class automation-specification model beyond the reviewed
  artifact JSON used by this prototype.
- General generation and validation of platform-specific workflows. The current
  n8n-shaped export is a single synthetic scenario and is not n8n-runtime tested.
- Automatic deployment to n8n, Zapier, or CRM platforms.
- Customer integration credential management for workflow execution.
- Automatic code execution or AI coding-worker dispatch.
- Pull-request creation.
- Preview provisioning.
- Verification-result ingestion.
- End-to-end delivery acceptance.

The first supported automation platform remains an open product
decision. Mentioning n8n, Zapier, or CRM workflows does not imply
existing integration support.

The current prototype adds an n8n-shaped, credential-free export and a
TellSmith-controlled synthetic executor for one inbound-lead scenario. This
does not establish n8n runtime compatibility or a real customer CRM
integration; those remain deferred until n8n is available for import/execution
verification.

### Account and collaboration capabilities

The following are not currently implemented:

- Email verification.
- Password recovery.
- Multi-factor authentication.
- Single sign-on.
- An invitation-management workflow.
- Distributed rate limiting.
- A designated reviewer/client approval workflow.
- Client delivery acceptance.

These are implementation gaps or future scope decisions, not
automatically permanent non-goals.

## Approval policy

Current code permits only organization `owner` and `admin` members
to approve artifacts.

The `engineer`, `reviewer`, and `client` membership roles exist, but
designated reviewer/client approval responsibilities are not
implemented.

Artifact approval changes its state and records the approver and
approval timestamp. It does not execute code, dispatch an AI worker,
or deploy an automation.

Task acceptance-criteria confirmation is a separate explicit action
restricted to authorized owners/admins. It makes a task ready for
manual handoff; it does not certify implementation success.

Open decisions include:

- Whether a designated reviewer must approve scope.
- Whether client sign-off is advisory or blocking.
- Whether submitter and approver must be different people.
- How approved requirements and scope revisions are versioned.
- How changes to confirmed task criteria affect readiness.
- What evidence is required before delivery is considered verified.

## Usability and engineering principles

- Keep the main user journey clear:
  **submit conversation → review findings → approve scope → hand off**.
- Use plain-language statuses and actionable error messages.
- Put run identifiers, retry details, raw JSON, and technical snapshots
  behind optional detail views.
- Preserve evidence and traceability without requiring users to
  understand the infrastructure.
- Reuse existing backend components where practical.
- Add complexity only when a demonstrated product or reliability
  requirement justifies it.
- Finish and verify the current milestone before expanding scope.

## Product success measures

Future validation should measure:

- Time from discovery material to an approved specification.
- Time from approved specification to a usable implementation handoff.
- Amount of manual correction required after AI analysis.
- Missing or unsupported findings.
- Rework caused by unclear or incorrect scope.
- Time to a validated working automation once execution is supported.

No customer outcomes, time savings, or delivery-quality improvements
are claimed as proven without supporting evidence.

## Related documentation

- [Documentation index](README.md)
- [Onboarding](onboarding.md)
- [Architecture](architecture.md)
- [Data and API design](data-api.md)
- [AI worker](ai-worker.md)
- [Software development lifecycle](sdlc.md)
- [Operations](operations.md)
- [Testing and evaluations](testing.md)
- [Roadmap](roadmap.md)
- [Current status](current-status.md)

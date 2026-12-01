# TellSmith data model

`organizations` is the tenant boundary. `projects.organization_id` references it with `RESTRICT`; project slugs are unique within an organization through `uq_project_org_slug` and are indexed by `ix_projects_organization_id`.

`users` owns credentials only. Email addresses have the original unique constraint plus `uq_users_email_lower`, preventing case variants from becoming distinct accounts.

`organization_memberships` is the user-to-tenant relationship. `uq_membership_org_user` prevents duplicate membership; its role check permits owner, admin, engineer, reviewer, and client. The organization and user indexes serve authorization and workspace listing queries.

`auth_sessions` stores only hashes of opaque cookie verifiers and CSRF tokens. Sessions cascade on user deletion. `ix_auth_sessions_user_active` supports user-session lookup and revocation without indexing raw credentials.

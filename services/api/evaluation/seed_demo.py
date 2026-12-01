"""Seed one ended lead-routing discovery call for demonstrations.

Creates an organization, a project, an owner login and a live session whose
transcript is a recorded discovery conversation, so the workspace can be shown
without running a live call, LiveKit or any provider.

Credentials come from the environment and are never defaulted or printed:

    $env:TELLSMITH_DEMO_EMAIL='demo@example.com'
    $env:TELLSMITH_DEMO_PASSWORD='<a long passphrase>'
    $env:PYTHONPATH='.'
    python evaluation/seed_demo.py

It writes transcript lines only. Scope items, locks, approvals and builds are
left to the normal extraction and review path, so what the demo shows is the
real pipeline rather than pre-baked output.
"""

import argparse
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

from pydantic import ValidationError
from sqlalchemy import select

from app.auth import hash_password
from app.config import get_settings
from app.db import SessionLocal
from app.schemas import LoginInput
from app.models import LiveSession, LiveSessionEvent, LiveSessionParticipant, Membership, Organization, Project, TranscriptLine, User

DEMO_ORG_SLUG = "tellsmith-demo"
DEMO_PROJECT_SLUG = "lead-routing-discovery"
MIN_PASSWORD_LENGTH = 12

# A lead-routing discovery call, as dialogue. The client states the problem and
# the rules; the engineer confirms them. Field names, regions, the mock CRM and
# the failure behaviour match docs/helpers/lead-demo-transcript.json so the
# existing automation fixtures stay applicable.
TRANSCRIPT: list[tuple[str, str]] = [
    ("client", "Thanks for making time. Our inbound leads are the problem, honestly."),
    ("client", "They come in through the website form and then they just sit there. Nobody picks them up for a day, sometimes two."),
    ("engineer", "When a lead sits for a day, what actually goes wrong downstream?"),
    ("client", "We lose it. If we do not respond the same morning the prospect has already talked to somebody else."),
    ("client", "And half the ones we do get are missing information, so the rep has to go back and ask."),
    ("engineer", "Which fields have to be there before a rep should ever see it?"),
    ("client", "Name, email, and region. Without those three it is not a usable lead."),
    ("engineer", "And if one of those is missing?"),
    ("client", "Reject it at the door and tell the sender what was missing. Do not put it in the queue."),
    ("engineer", "Understood. Once a lead is complete, where does it need to go?"),
    ("client", "By region. North America goes to the north-america queue, Europe goes to the eu queue."),
    ("engineer", "What about a region that is not one of those two?"),
    ("client", "Reject it. We only cover those two right now, and a lead we cannot service should not look like one we can."),
    ("engineer", "Does anything else need the lead besides the queue?"),
    ("client", "It has to land in the CRM. That is where the reps actually work."),
    ("engineer", "I will post it to the CRM and keep the receipt it returns, so there is a record the lead was accepted."),
    ("client", "Yes. And I want to know when that fails, not find out next week."),
    ("engineer", "If the CRM returns an error the run records the failure and stops rather than retrying blindly. You will see it."),
    ("client", "Good. One more thing. Some leads are urgent and we treat them differently."),
    ("engineer", "Should priority be required on every lead, or optional?"),
    ("client", "Capture it when it is there. Do not reject a lead for not having it."),
    ("engineer", "So priority is carried through to the CRM but never required. That is everything I need for a first version."),
]


def _required_env(name: str) -> str:
    value = (os.environ.get(name) or "").strip()
    if not value:
        sys.exit(f"{name} is required. Set it in the environment; this script never defaults credentials.")
    return value


def _participant_identity(user_id: uuid.UUID) -> str:
    return f"user-{user_id}-demo-seed"


def seed(force: bool) -> int:
    settings = get_settings()
    if settings.app_env == "production":
        sys.exit("Refusing to seed demo data with APP_ENV=production.")

    email = _required_env("TELLSMITH_DEMO_EMAIL")
    # Validate through the same type the login endpoint uses. Writing the user row
    # directly would otherwise happily create an account that /auth/login rejects
    # with 422 -- reserved domains such as .invalid fail here, not at seed time.
    try:
        email = str(LoginInput(email=email, password="placeholder").email)
    except ValidationError:
        sys.exit(f"TELLSMITH_DEMO_EMAIL is not an address the API will accept at login: {email}")
    password = _required_env("TELLSMITH_DEMO_PASSWORD")
    if len(password) < MIN_PASSWORD_LENGTH:
        sys.exit(f"TELLSMITH_DEMO_PASSWORD must be at least {MIN_PASSWORD_LENGTH} characters, matching registration.")

    db = SessionLocal()
    try:
        existing = db.scalar(select(Organization).where(Organization.slug == DEMO_ORG_SLUG))
        if existing is not None and not force:
            print(f"Demo organization {DEMO_ORG_SLUG} already exists ({existing.id}). Pass --force to seed another session.")
            return 0

        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(id=uuid.uuid4(), email=email, password_hash=hash_password(password))
            db.add(user)
            db.flush()
            created_login = True
        else:
            # Never silently reset an existing account's password.
            created_login = False

        organization = existing
        if organization is None:
            organization = Organization(id=uuid.uuid4(), name="TellSmith Demo", slug=DEMO_ORG_SLUG)
            db.add(organization)
            db.flush()

        membership = db.scalar(select(Membership).where(
            Membership.organization_id == organization.id, Membership.user_id == user.id))
        if membership is None:
            db.add(Membership(id=uuid.uuid4(), organization_id=organization.id, user_id=user.id, role="owner"))

        project = db.scalar(select(Project).where(
            Project.organization_id == organization.id, Project.slug == DEMO_PROJECT_SLUG))
        if project is None:
            project = Project(id=uuid.uuid4(), organization_id=organization.id, name="Lead routing discovery",
                              slug=DEMO_PROJECT_SLUG, description="Recorded lead-routing discovery call for demonstrations.")
            db.add(project)
            db.flush()

        started = datetime.now(timezone.utc) - timedelta(minutes=len(TRANSCRIPT) + 5)
        session = LiveSession(id=uuid.uuid4(), organization_id=organization.id, project_id=project.id,
                              room_name=f"tellsmith-demo-{uuid.uuid4().hex}", status="ended",
                              created_by_user_id=user.id, engineer_user_id=user.id,
                              started_at=started, ended_at=started + timedelta(minutes=len(TRANSCRIPT)),
                              ended_by_user_id=user.id)
        db.add(session)
        db.flush()

        identity = _participant_identity(user.id)
        engineer = LiveSessionParticipant(id=uuid.uuid4(), live_session_id=session.id, user_id=user.id,
                                          identity=identity, device_id="demo-seed", role_snapshot="owner",
                                          joined_at=started, left_at=session.ended_at)
        db.add(engineer)
        db.flush()
        session.engineer_participant_id = engineer.id
        session.engineer_external_participant_id = identity

        for index, (speaker, text) in enumerate(TRANSCRIPT, start=1):
            # The client has no account, so their lines are attributed to an external
            # speaker rather than a participant row, which requires a user.
            is_engineer = speaker == "engineer"
            db.add(TranscriptLine(
                id=uuid.uuid4(), live_session_id=session.id, line_id=f"demo-{index:03d}",
                speaker_participant_id=engineer.id if is_engineer else None,
                speaker_external_participant_id=identity if is_engineer else "client-1",
                speaker_identity=identity if is_engineer else "client-1",
                text=text, occurred_at=started + timedelta(seconds=index * 25), source="demo-seed",
            ))

        db.add(LiveSessionEvent(id=uuid.uuid4(), live_session_id=session.id, actor_user_id=user.id,
                                event_type="live.session.ended", payload={"source": "demo-seed"}))
        db.commit()
    finally:
        db.close()

    print("Seeded the lead-routing discovery demo.")
    print(f"  organization : {organization.id} ({DEMO_ORG_SLUG})")
    print(f"  project      : {project.id} ({DEMO_PROJECT_SLUG})")
    print(f"  live session : {session.id} (ended, {len(TRANSCRIPT)} transcript lines)")
    print(f"  login        : {email}" + ("" if created_login else "  (existing account, password unchanged)"))
    print("Run scope extraction from the workspace to produce requirements from this transcript.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed an ended lead-routing discovery call for demonstrations.")
    parser.add_argument("--force", action="store_true", help="Seed another session even if the demo organization exists.")
    return seed(parser.parse_args().force)


if __name__ == "__main__":
    raise SystemExit(main())

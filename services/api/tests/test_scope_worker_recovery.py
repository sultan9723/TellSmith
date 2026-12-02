"""Worker recovery for scope extraction: pointers, the idle sweep, and transactions.

Real PostgreSQL from DATABASE_URL with uuid-suffixed isolation, matching the rest
of the suite. No provider is called; the analyzer is a local fake.
"""

import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.analysis_worker import enqueue_scope_work, process_run, release_finished_scope_runs, utcnow
from app.db import SessionLocal
from app.main import app
from app.models import LiveSession, ScopeExtractionState, TextAnalysisRun, TranscriptLine

ORIGIN = "http://localhost:3000"
PASSWORD = "correct-horse-battery-staple"


def _account(client: TestClient, prefix: str):
    auth = client.post("/api/v1/auth/register", json={"email": f"{prefix}-{uuid.uuid4().hex}@example.com", "password": PASSWORD}).json()
    headers = {"Origin": ORIGIN, "X-CSRF-Token": auth["csrf_token"]}
    org = client.post("/api/v1/organizations", json={"name": f"Org {prefix}", "slug": f"org-{uuid.uuid4().hex[:12]}"}, headers=headers).json()
    project = client.post(f"/api/v1/organizations/{org['id']}/projects", json={"name": "Scope", "slug": f"scope-{uuid.uuid4().hex[:8]}"}, headers=headers).json()
    session = client.post(f"/api/v1/projects/{project['id']}/live-sessions", headers=headers).json()
    user = client.get("/api/v1/auth/me").json()
    return headers, org, project, session, user


def _line(client, headers, session, line_id="worker-1", text="We need regional routing."):
    assert client.post(f"/api/v1/live-sessions/{session['id']}/transcript-lines", json={
        "line_id": line_id, "speaker_external_participant_id": "client-1",
        "occurred_at": datetime.now(timezone.utc).isoformat(), "text": text,
    }, headers=headers).status_code == 201


def _scope_run(db, org, project, session, user, status="failed", **kwargs):
    payload = {"source_text": "[client-1] We need regional routing.",
               "source_id": f"transcript:{session['id']}", "scope_line_ids": ["worker-1"]}
    run = TextAnalysisRun(id=uuid.uuid4(), organization_id=uuid.UUID(org["id"]), project_id=uuid.UUID(project["id"]),
                          live_session_id=uuid.UUID(session["id"]), requested_by_user_id=uuid.UUID(user["id"]),
                          idempotency_key=f"worker-{uuid.uuid4().hex}", request_hash="c" * 64, request_payload=payload,
                          provider="test", model="fixture", prompt_version="scope", schema_version="scope",
                          run_kind="scope", status=status, updated_at=utcnow(), **kwargs)
    db.add(run)
    db.flush()
    return run


def _reset_extraction(session):
    """Clear what posting a transcript line already enqueued in the background.

    ingest_transcript_line schedules enqueue_scope_work, so a fresh session
    arrives here with a run and a pointer already in place.
    """
    with SessionLocal() as db:
        state = db.get(ScopeExtractionState, uuid.UUID(session["id"]))
        if state is not None:
            state.active_run_id = None
            state.last_processed_line_id = None
        db.flush()
        for run in db.scalars(select(TextAnalysisRun).where(
                TextAnalysisRun.live_session_id == uuid.UUID(session["id"]))).all():
            db.delete(run)
        db.commit()


def _point_state_at(db, session, run_id):
    state = db.get(ScopeExtractionState, uuid.UUID(session["id"]))
    if state is None:
        state = ScopeExtractionState(session_id=uuid.UUID(session["id"]))
        db.add(state)
    state.active_run_id = run_id
    db.flush()
    return state


def test_failed_run_releases_its_extraction_pointer():
    """A provider failure used to wedge the session: the pointer was never cleared
    and enqueue_scope_work skips any session that still has one."""
    with TestClient(app) as client:
        headers, org, project, session, user = _account(client, "release-failed")
        _line(client, headers, session)
        with SessionLocal() as db:
            run = _scope_run(db, org, project, session, user, status="failed", error_code="provider_error")
            _point_state_at(db, session, run.id)
            db.commit()

        assert release_finished_scope_runs() >= 1

        with SessionLocal() as db:
            assert db.get(ScopeExtractionState, uuid.UUID(session["id"])).active_run_id is None


def test_release_leaves_a_live_run_alone():
    with TestClient(app) as client:
        headers, org, project, session, user = _account(client, "release-live")
        _line(client, headers, session)
        with SessionLocal() as db:
            run = _scope_run(db, org, project, session, user, status="running",
                             lease_owner="someone", lease_expires_at=utcnow())
            _point_state_at(db, session, run.id)
            db.commit()
            run_id = run.id

        release_finished_scope_runs()

        with SessionLocal() as db:
            assert db.get(ScopeExtractionState, uuid.UUID(session["id"])).active_run_id == run_id


def test_released_session_can_be_enqueued_again():
    """The point of releasing: drafting works after a failure instead of wedging."""
    with TestClient(app) as client:
        headers, org, project, session, user = _account(client, "release-requeue")
        _line(client, headers, session)
        _reset_extraction(session)
        with SessionLocal() as db:
            run = _scope_run(db, org, project, session, user, status="failed", error_code="provider_unavailable")
            _point_state_at(db, session, run.id)
            db.commit()

        with SessionLocal() as db:
            assert enqueue_scope_work(db, session_id=uuid.UUID(session["id"])) == 0, "a wedged session must not enqueue"
            db.commit()

        release_finished_scope_runs()

        with SessionLocal() as db:
            assert enqueue_scope_work(db, session_id=uuid.UUID(session["id"])) == 1
            db.commit()


def test_idle_sweep_skips_ended_sessions_but_honours_an_explicit_request():
    """The sweep re-read every session ever created, burning provider quota on
    calls that finished long ago and starving the draft someone is waiting on."""
    with TestClient(app) as client:
        headers, org, project, session, _user = _account(client, "sweep-ended")
        _line(client, headers, session)
        _reset_extraction(session)
        with SessionLocal() as db:
            db.get(LiveSession, uuid.UUID(session["id"])).status = "ended"
            db.commit()

        with SessionLocal() as db:
            enqueue_scope_work(db)
            db.commit()
        with SessionLocal() as db:
            swept = db.scalar(select(TextAnalysisRun).where(
                TextAnalysisRun.live_session_id == uuid.UUID(session["id"])))
            assert swept is None, "the idle sweep must leave an ended call alone"

        # A person asking for a draft on that same ended call still works.
        with SessionLocal() as db:
            assert enqueue_scope_work(db, session_id=uuid.UUID(session["id"])) == 1
            db.commit()


def test_idle_sweep_still_picks_up_an_open_session():
    with TestClient(app) as client:
        headers, _org, _project, session, _user = _account(client, "sweep-open")
        _line(client, headers, session)
        _reset_extraction(session)
        with SessionLocal() as db:
            assert db.get(LiveSession, uuid.UUID(session["id"])).status == "created"
            enqueue_scope_work(db)
            db.commit()
        with SessionLocal() as db:
            assert db.scalar(select(TextAnalysisRun).where(
                TextAnalysisRun.live_session_id == uuid.UUID(session["id"]))) is not None


@pytest.mark.anyio
async def test_no_database_transaction_is_held_across_the_provider_call():
    """An open transaction across the provider call left the connection "idle in
    transaction" for the whole request, holding locks other workers needed."""
    observed: dict[str, bool] = {}

    with TestClient(app) as client:
        headers, org, project, session, user = _account(client, "no-txn")
        _line(client, headers, session)
        with SessionLocal() as db:
            run = _scope_run(db, org, project, session, user, status="queued")
            _point_state_at(db, session, run.id)
            db.commit()
            run_id = run.id

        db = SessionLocal()
        try:
            async def analyzer(_settings, _payload):
                # Called exactly where the real Groq request happens.
                observed["in_transaction"] = db.in_transaction()
                raise RuntimeError("fake provider stop")

            await process_run(run_id, analyzer=analyzer, db=db)
        finally:
            db.close()

    assert observed.get("in_transaction") is False, "a transaction was open during the provider call"


@pytest.fixture
def anyio_backend():
    return "asyncio"


def test_sweep_does_not_repoint_at_a_run_that_already_failed():
    """Releasing a dead pointer and re-pointing at it once a second is a loop.

    The sweep used to re-attach the session to the same failed run, so the
    release sweep and the enqueue sweep undid each other forever.
    """
    with TestClient(app) as client:
        headers, _org, _project, session, _user = _account(client, "sweep-dead")
        _line(client, headers, session)
        _reset_extraction(session)

        # One sweep creates the run for this batch; fail it as the provider would.
        with SessionLocal() as db:
            assert enqueue_scope_work(db, session_id=uuid.UUID(session["id"])) == 1
            db.commit()
        with SessionLocal() as db:
            run = db.scalar(select(TextAnalysisRun).where(
                TextAnalysisRun.live_session_id == uuid.UUID(session["id"])))
            run.status = "failed"
            run.error_code = "provider_unavailable"
            db.commit()

        release_finished_scope_runs()
        with SessionLocal() as db:
            assert db.get(ScopeExtractionState, uuid.UUID(session["id"])).active_run_id is None

        # The next sweep must leave it alone instead of re-pointing at the corpse.
        with SessionLocal() as db:
            enqueue_scope_work(db)
            enqueue_scope_work(db, session_id=uuid.UUID(session["id"]))
            db.commit()
        with SessionLocal() as db:
            assert db.get(ScopeExtractionState, uuid.UUID(session["id"])).active_run_id is None


def test_deadline_exceeded_is_reported_as_itself_and_not_retried():
    """Our own deadline is not a provider outage.

    It used to be reported as provider_unavailable and marked retryable, so a run
    whose deadline had passed was requeued to fail instantly, over and over.
    """
    from fastapi import HTTPException

    from app.analysis_worker import _failure

    code, _message, retryable, _after = _failure(HTTPException(status_code=504, detail="Text analysis deadline exceeded"))
    assert code == "deadline_exceeded"
    assert retryable is False
    # A real provider timeout still reads as one, and is still worth retrying.
    code, _message, retryable, _after = _failure(HTTPException(status_code=504, detail="Groq text analysis timed out"))
    assert code == "provider_unavailable" and retryable is True


@pytest.mark.anyio
async def test_a_retry_past_the_deadline_fails_now_with_the_real_reason():
    """Groq's Retry-After is routinely longer than DEADLINE_SECONDS.

    Scheduling that retry guaranteed a run that could never succeed, so the run
    must stop now and keep the reason it actually failed for.
    """
    from fastapi import HTTPException

    with TestClient(app) as client:
        headers, org, project, session, user = _account(client, "deadline-retry")
        _line(client, headers, session)
        _reset_extraction(session)
        with SessionLocal() as db:
            run = _scope_run(db, org, project, session, user, status="queued")
            _point_state_at(db, session, run.id)
            db.commit()
            run_id = run.id

        async def rate_limited(_settings, _payload):
            raise HTTPException(status_code=429, detail="Groq rate limited", headers={"Retry-After": "900"})

        db = SessionLocal()
        try:
            await process_run(run_id, analyzer=rate_limited, db=db)
        finally:
            db.close()

        with SessionLocal() as db:
            done = db.get(TextAnalysisRun, run_id)
            assert done.status == "failed", "a retry it can never reach must not look queued"
            assert done.error_code == "rate_limited", "the real reason must survive"
            assert done.retry_after_at is None
            assert "past the deadline" in done.error_message
            # And the session is released, so the engineer can draft again.
            assert db.get(ScopeExtractionState, uuid.UUID(session["id"])).active_run_id is None

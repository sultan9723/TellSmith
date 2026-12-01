"""Committed, isolated PostgreSQL state; real HTTP and worker subprocesses, fake provider."""
import asyncio
import os
import socket
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from app.analysis_worker import _claim, process_run, utcnow
from app.config import get_settings
from app.db import Base, engine
from app.models import ScopeExtractionState, ScopeItem, TextAnalysisRun, TranscriptLine

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def isolated(monkeypatch):
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", 8011))
        except OSError:
            pytest.fail("Port 8011 is occupied; stop the other TellSmith test harness first")
    schema = "test_analysis_" + uuid.uuid4().hex
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    isolated_engine = create_engine(get_settings().database_url, connect_args={"options": f"-c search_path={schema}"})
    Base.metadata.create_all(isolated_engine)
    sessions = sessionmaker(isolated_engine, expire_on_commit=False)
    monkeypatch.setattr("app.analysis_worker.SessionLocal", sessions)
    env = {**os.environ, "PGOPTIONS": f"-c search_path={schema}", "TELLSMITH_TEST_HARNESS": "1",
           "CORS_ORIGINS": "http://localhost:3011", "AGENT_ENABLED": "false", "PYTHONPATH": str(ROOT)}
    # Port 8011 belongs to TellSmith's test harness, never the ACDS service.
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "evaluation.mvp_app:app", "--host", "127.0.0.1", "--port", "8011"],
                              cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        with httpx.Client(base_url="http://127.0.0.1:8011/api/v1", timeout=15) as client:
            for _ in range(100):
                assert server.poll() is None, "Isolated API failed to start (check port 8011)"
                try:
                    if client.get("/health/live").is_success:
                        break
                except httpx.ConnectError:
                    pass
                time.sleep(.1)
            else:
                pytest.fail("Isolated API did not become ready")
            registration = client.post("/auth/register", json={"email": f"{uuid.uuid4()}@example.com", "password": "isolated-test-passphrase"})
            assert registration.status_code == 201, registration.text
            client.headers.update({"Origin": "http://localhost:3011", "X-CSRF-Token": registration.json()["csrf_token"]})
            org = client.post("/organizations", json={"name": "Isolated", "slug": "isolated"}).json()
            project = client.post(f"/organizations/{org['id']}/projects", json={"name": "Isolated", "slug": "isolated"}).json()
            meeting = client.post(f"/projects/{project['id']}/live-sessions").json()
            yield client, sessions, env, org, project, meeting, registration.json()
    finally:
        server.terminate()
        server.wait(timeout=15)
        isolated_engine.dispose()
        # Only the randomly named schema created by this fixture is removed.
        with engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))


def make_run(isolated):
    client, sessions, _, org, project, meeting, _ = isolated
    user = client.get("/auth/me").json()
    with sessions() as db:
        run = TextAnalysisRun(id=uuid.uuid4(), organization_id=uuid.UUID(org["id"]),
            project_id=uuid.UUID(project["id"]), live_session_id=uuid.UUID(meeting["id"]),
            requested_by_user_id=uuid.UUID(user["id"]), idempotency_key=uuid.uuid4().hex,
            request_hash="a" * 64, request_payload={"source_text": "Only export approved records."},
            provider="test", model="process-fixture", prompt_version="test", schema_version="test", updated_at=utcnow())
        db.add(run)
        db.commit()
        return run.id


def make_scope_run(isolated):
    client, sessions, _, org, project, meeting, _ = isolated
    user = client.get("/auth/me").json()
    with sessions() as db:
        line = TranscriptLine(id=uuid.uuid4(), live_session_id=uuid.UUID(meeting["id"]), line_id="restart-scope-line",
                              speaker_external_participant_id="engineer-scope", speaker_identity="engineer-scope",
                              text="Create a durable queue.", occurred_at=utcnow(), source="fixture")
        db.add(line)
        db.flush()
        payload = {"source_text": "[engineer-scope] Create a durable queue.", "source_id": f"transcript:{meeting['id']}", "scope_line_ids": [line.line_id]}
        run = TextAnalysisRun(id=uuid.uuid4(), organization_id=uuid.UUID(org["id"]), project_id=uuid.UUID(project["id"]),
            live_session_id=uuid.UUID(meeting["id"]), requested_by_user_id=uuid.UUID(user["id"]),
            idempotency_key="restart-scope", request_hash="b" * 64, request_payload=payload,
            provider="test", model="process-fixture", prompt_version="scope", schema_version="scope",
            run_kind="scope", status="queued", updated_at=utcnow())
        db.add(run)
        db.flush()
        db.add(ScopeExtractionState(session_id=uuid.UUID(meeting["id"]), active_run_id=run.id))
        db.commit()
        return run.id


def test_concurrent_http_idempotency_and_cross_tenant_operations(isolated):
    client, sessions, _, _, _, meeting, _ = isolated
    route = f"/live-sessions/{meeting['id']}/text-analysis"
    def submit(source):
        return client.post(route, headers={"Idempotency-Key": "concurrent"}, json={"source_text": source})
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(submit, ["Export approved records."] * 2))
    assert all(r.status_code in {200, 202} for r in responses)
    run_id = responses[0].json()["id"]
    assert responses[1].json()["id"] == run_id
    assert submit("Different payload").status_code == 409
    with sessions() as db:
        assert len(db.scalars(select(TextAnalysisRun)).all()) == 1
    with httpx.Client(base_url=str(client.base_url)) as outsider:
        registered = outsider.post("/auth/register", json={"email": "outsider@example.com", "password": "isolated-test-passphrase"})
        outsider.headers.update({"Origin": "http://localhost:3011", "X-CSRF-Token": registered.json()["csrf_token"]})
        assert outsider.get(f"/text-analysis-runs/{run_id}").status_code == 404
        for suffix in ("cancel", "retry"):
            assert outsider.post(f"/text-analysis-runs/{run_id}/{suffix}").status_code == 404
        assert outsider.post(route, json={"source_text": "Private"}).status_code == 404


def test_worker_termination_restart_and_fresh_session_result(isolated):
    client, sessions, env, *_ = isolated
    run_id = make_run(isolated)
    script = """
import asyncio, sys, uuid
from app.analysis_worker import process_run
async def blocked(*args):
    await asyncio.sleep(120)
asyncio.run(process_run(uuid.UUID(sys.argv[1]), analyzer=blocked))
"""
    worker = subprocess.Popen([sys.executable, "-c", script, str(run_id)], cwd=ROOT, env=env)
    try:
        for _ in range(100):
            with sessions() as db:
                if db.get(TextAnalysisRun, run_id).status == "running":
                    break
            time.sleep(.1)
        else:
            pytest.fail("Worker did not claim run")
        assert worker.poll() is None
    finally:
        worker.terminate()
        worker.wait(timeout=10)
    with sessions() as db:
        run = db.get(TextAnalysisRun, run_id)
        assert run.attempts == 1 and run.result is None
        # Advance the lease clock without waiting 90 seconds in the test.
        run.lease_expires_at = utcnow() - timedelta(seconds=1)
        db.commit()
    restart = """
import asyncio, sys, uuid
from app.analysis_worker import process_run, recover_stale_runs
from evaluation.mvp_app import fixture_analysis
assert recover_stale_runs() == 1
asyncio.run(process_run(uuid.UUID(sys.argv[1]), analyzer=fixture_analysis))
asyncio.run(process_run(uuid.UUID(sys.argv[1]), analyzer=fixture_analysis))
"""
    subprocess.run([sys.executable, "-c", restart, str(run_id)], cwd=ROOT, env=env, check=True, timeout=20)
    with sessions() as db:
        run = db.get(TextAnalysisRun, run_id)
        assert run.status == "succeeded" and run.attempts == 2
        assert run.result["requirements"][0]["statement"] == "Only export approved records."
    assert client.get(f"/text-analysis-runs/{run_id}").json()["status"] == "succeeded"


def test_scope_worker_process_restart_materializes_without_new_transcript(isolated):
    client, sessions, env, *_ = isolated
    run_id = make_scope_run(isolated)
    blocked = """
import asyncio, sys, uuid
from app.analysis_worker import process_run
async def blocked(*args):
    await asyncio.sleep(120)
asyncio.run(process_run(uuid.UUID(sys.argv[1]), analyzer=blocked))
"""
    worker = subprocess.Popen([sys.executable, "-c", blocked, str(run_id)], cwd=ROOT, env=env)
    try:
        for _ in range(100):
            with sessions() as db:
                if db.get(TextAnalysisRun, run_id).status == "running":
                    break
            time.sleep(.1)
        else:
            pytest.fail("Scope worker did not claim run")
    finally:
        worker.terminate()
        worker.wait(timeout=10)
    with sessions() as db:
        run = db.get(TextAnalysisRun, run_id)
        run.lease_expires_at = utcnow() - timedelta(seconds=1)
        db.commit()
    restart = """
import asyncio, sys, uuid
from app.analysis_worker import process_run, recover_stale_runs
from evaluation.mvp_app import fixture_analysis
assert recover_stale_runs() == 1
asyncio.run(process_run(uuid.UUID(sys.argv[1]), analyzer=fixture_analysis))
"""
    subprocess.run([sys.executable, "-c", restart, str(run_id)], cwd=ROOT, env=env, check=True, timeout=20)
    with sessions() as db:
        run = db.get(TextAnalysisRun, run_id)
        state = db.get(ScopeExtractionState, uuid.UUID(isolated[5]["id"]))
        items = db.scalars(select(ScopeItem).where(ScopeItem.live_session_id == uuid.UUID(isolated[5]["id"]))).all()
        assert run.status == "succeeded" and run.attempts == 2
        assert state.last_processed_line_id == "restart-scope-line" and state.active_run_id is None
        assert len(items) == 1
    assert client.get(f"/text-analysis-runs/{run_id}").json()["status"] == "succeeded"


def test_competing_sessions_and_stale_success_or_failure_cannot_publish(isolated):
    _, sessions, *_ = isolated
    run_id = make_run(isolated)
    def claim(owner):
        with sessions() as db:
            return _claim(run_id, owner, db) is not None
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(claim, ["one", "two"])) == [False, True]
    with sessions() as db:
        assert db.get(TextAnalysisRun, run_id).attempts == 1
    for fail in (False, True):
        for replacement in ("cancelled", "running"):
            run_id = make_run(isolated)
            async def late(*_args):
                with sessions() as other:
                    current = other.get(TextAnalysisRun, run_id)
                    current.status = replacement
                    current.lease_owner = "new-worker"
                    current.attempts += 1
                    other.commit()
                if fail:
                    raise HTTPException(503, "late error")
                return {"requirements": []}
            asyncio.run(process_run(run_id, owner="stale-worker", analyzer=late))
            with sessions() as db:
                current = db.get(TextAnalysisRun, run_id)
                assert current.status == replacement and current.result is None
                assert current.lease_owner == "new-worker"


@pytest.mark.parametrize("status,detail", [(401, "Unauthorized"), (503, "not configured"), (502, "Invalid output")])
def test_non_retryable_provider_failures(isolated, status, detail):
    _, sessions, *_ = isolated
    run_id = make_run(isolated)
    async def fail(*_args):
        raise HTTPException(status, detail)
    asyncio.run(process_run(run_id, analyzer=fail))
    with sessions() as db:
        run = db.get(TextAnalysisRun, run_id)
        assert run.status == "failed" and run.attempts == 1


def test_retry_delay_and_deadline_budget(isolated):
    _, sessions, *_ = isolated
    run_id = make_run(isolated)
    async def fail(*_args):
        raise HTTPException(429, "limited", headers={"Retry-After": "10"})
    asyncio.run(process_run(run_id, analyzer=fail))
    with sessions() as db:
        run = db.get(TextAnalysisRun, run_id)
        assert run.status == "queued" and run.attempts == 1
        assert _claim(run_id, "early", db) is None
        run.retry_after_at = utcnow() - timedelta(seconds=1)
        run.deadline_at = utcnow() - timedelta(seconds=1)
        db.commit()
    async def unexpected(*_args):
        pytest.fail("Expired run must not call provider")
    asyncio.run(process_run(run_id, analyzer=unexpected))
    with sessions() as db:
        assert db.get(TextAnalysisRun, run_id).status == "failed"

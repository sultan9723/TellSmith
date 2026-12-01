"""Give browser acceptance its own database schema, invisible to live workers."""
import os
import uuid
from contextlib import asynccontextmanager

from sqlalchemy import create_engine, text

if os.environ.get("TELLSMITH_TEST_HARNESS") != "1":
    raise RuntimeError("Browser fixtures require TELLSMITH_TEST_HARNESS=1")

from app.config import get_settings  # noqa: E402

schema = "test_browser_" + uuid.uuid4().hex
admin_engine = create_engine(get_settings().database_url)
with admin_engine.begin() as connection:
    connection.execute(text(f'CREATE SCHEMA "{schema}"'))
os.environ["PGOPTIONS"] = f"-c search_path={schema}"

from app.db import Base, engine  # noqa: E402
from evaluation.mvp_app import app, lifespan as fixture_lifespan  # noqa: E402

Base.metadata.create_all(engine)


@asynccontextmanager
async def lifespan(application):
    try:
        async with fixture_lifespan(application):
            yield
    finally:
        engine.dispose()
        with admin_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin_engine.dispose()


app.router.lifespan_context = lifespan

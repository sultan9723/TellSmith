"""Opt-in provider reproduction of stored input; never changes runs or scope."""
import argparse
import asyncio
import logging
import uuid

from fastapi import HTTPException

from app.config import get_settings
from app.db import SessionLocal
from app.models import TextAnalysisRun
from app.text_analysis import TextAnalysisInput, analyze_text


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("run_id", type=uuid.UUID)
    parser.add_argument("--live", action="store_true", required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    with SessionLocal() as db:
        run = db.get(TextAnalysisRun, args.run_id)
        if run is None or run.run_kind != "scope":
            raise SystemExit("Scope run not found")
        data = TextAnalysisInput.model_validate(run.request_payload)
    try:
        result = await analyze_text(get_settings(), data)
        print({"status": "succeeded", "requirements": len(result.requirements), "questions": len(result.clarification_questions)})
    except HTTPException as exc:
        print({"status": exc.status_code, "safe_detail": exc.detail})
        raise SystemExit(1) from None


if __name__ == "__main__":
    asyncio.run(main())

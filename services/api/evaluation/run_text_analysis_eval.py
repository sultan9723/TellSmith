"""Offline evaluation harness; live Groq calls require --live --allow-live-groq."""
import argparse
import asyncio
import json
from pathlib import Path

from app.config import get_settings
from app.text_analysis import TextAnalysisInput, analyze_text


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--allow-live-groq", action="store_true")
    args = parser.parse_args()
    if args.live and not args.allow_live_groq:
        raise SystemExit("Live evaluation is opt-in: pass --live --allow-live-groq")
    dataset = json.loads((Path(__file__).with_name("text_analysis_dataset.json")).read_text(encoding="utf-8"))
    if args.live:
        asyncio.run(_live(dataset))
    else:
        print(json.dumps({"dataset": dataset["version"], "cases": len(dataset["cases"]), "mode": "offline", "note": "Offline cases are fixtures for mapping/evidence checks; no provider was called."}, indent=2))


async def _live(dataset: dict) -> None:
    results = []
    for case in dataset["cases"][:10]:
        result = await analyze_text(get_settings(), TextAnalysisInput(source_text=case["source"]))
        results.append({"id": case["id"], "requirements": len(result.requirements), "decisions": len(result.decisions), "questions": len(result.clarification_questions)})
    print(json.dumps({"dataset": dataset["version"], "mode": "live-groq", "results": results}, indent=2))


if __name__ == "__main__":
    main()

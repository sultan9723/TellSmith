# Text-analysis evaluation

Run the deterministic fixture inventory without network access:

```powershell
$env:PYTHONPATH='.'
python evaluation/run_text_analysis_eval.py
```

Live Groq evaluation is explicitly opt-in and bounded to the first ten cases:

```powershell
$env:PYTHONPATH='.'
python evaluation/run_text_analysis_eval.py --live --allow-live-groq
```

The live command requires `GROQ_API_KEY` and never runs as part of normal tests. It reports provider output counts; it is not a substitute for mocked mapping tests or human model-quality review.

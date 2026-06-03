# IndustryMatcher — Agent Instructions

## What this project does
Classifies companies into primary/secondary industries using a local LLM via Ollama (`qwen2.5:14b`), with structured JSON output and batch support.

## Environment (inside container)
- Ollama is at `http://ollama:11434` (set via `OLLAMA_URL` env var — already wired)
- Input data: `data/plugging_matches.json`
- Output: `data/classified_sample.json` or any CSV you write to `data/`

## How to run

### Single company (Ollama)
```bash
python classify.py classify "Acme Drilling Co" --address "Midland, TX"
```

### Full batch JSON → CSV (Ollama)
```bash
python classify.py batch-json data/plugging_matches.json data/output.csv --workers 4
```

## Iteration goal
Achieve high-quality industry classifications across all records in `data/plugging_matches.json`.
"Adequate result" means:
- `confidence_score >= 0.75` on at least 90% of records
- No blank `primary_industry` fields
- Errors are retried with adjusted prompts

## Autonomous iteration strategy
1. Run `classify.py batch-json data/plugging_matches.json data/output.csv` on the full dataset
2. Inspect output — flag records with low confidence or errors
3. Adjust the `SYSTEM_PROMPT` or prompt construction in the script for weak results
4. Re-run only the failing records (edit `LIMIT` or filter the input JSON)
5. Merge results back into `data/classified_sample.json`
6. Repeat until the 90%/0.75 threshold is met
7. Write a brief `data/run_summary.md` describing what changed and final stats

## Constraints
- Do not delete `data/plugging_matches.json` (source of truth)
- Write intermediate outputs to `data/` with descriptive names (e.g. `data/pass2_output.csv`)
- Commit changes to the repo when a meaningful milestone is reached

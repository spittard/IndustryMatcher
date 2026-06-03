import json
import os
import sys
import csv
import time
import argparse
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate")
MODEL = "qwen2.5:14b"
MAX_RETRIES = 3
RETRY_DELAY = 2  # seconds between retries, multiplied by attempt number

FORMAT_SCHEMA = {
    "type": "object",
    "properties": {
        "primary_industry": {"type": "string"},
        "secondary_industry": {"type": "string"},
        "confidence_score": {"type": "number", "minimum": 0, "maximum": 1},
    },
    "required": ["primary_industry", "secondary_industry", "confidence_score"],
}

SYSTEM_PROMPT = (
    "You are a corporate data enrichment tool. "
    "Return exact industry classifications based on standard industry definitions."
)


def classify_company(name: str, address: str = "") -> dict:
    prompt = (
        f"Analyze the following company and determine its likeliest industries.\n"
        f"Company Name: {name}\n"
        f"Location/Address: {address or 'Not Provided'}"
    )
    payload = {
        "model": MODEL,
        "prompt": prompt,
        "system": SYSTEM_PROMPT,
        "stream": False,
        "format": FORMAT_SCHEMA,
        "options": {"num_predict": 100},
    }
    for attempt in range(MAX_RETRIES):
        try:
            resp = requests.post(OLLAMA_URL, json=payload, timeout=120)
            resp.raise_for_status()
            return json.loads(resp.json()["response"])
        except Exception:
            if attempt == MAX_RETRIES - 1:
                raise
            time.sleep(RETRY_DELAY * (attempt + 1))


def classify_batch(companies: list[dict], workers: int = 4) -> list[dict]:
    """Concurrently classify a list of {"name": ..., "address": ...} dicts."""
    results = [None] * len(companies)
    total = len(companies)
    done = 0

    def _process(idx: int, company: dict):
        name = company.get("name", "")
        address = company.get("address", "")
        try:
            classification = classify_company(name, address)
            return idx, {**company, **classification, "error": ""}
        except Exception as exc:
            return idx, {
                **company,
                "primary_industry": "",
                "secondary_industry": "",
                "confidence_score": "",
                "error": str(exc),
            }

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(_process, i, c): i for i, c in enumerate(companies)}
        for future in as_completed(futures):
            idx, result = future.result()
            results[idx] = result
            done += 1
            print(f"\r  {done}/{total} classified", end="", flush=True)
    print()
    return results


def run_single(name: str, address: str = ""):
    result = classify_company(name, address)
    print(json.dumps(result, indent=2))


def run_batch_csv(
    input_path: str,
    output_path: str,
    name_col: str,
    address_col: str,
    workers: int,
):
    with open(input_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    if not rows:
        print("Input CSV is empty.")
        return

    companies = [
        {"name": r.get(name_col, ""), "address": r.get(address_col, ""), "_orig": r}
        for r in rows
    ]
    print(f"Processing {len(companies)} companies with {workers} workers...")
    results = classify_batch(companies, workers=workers)

    out_fields = list(rows[0].keys())
    for field in ["primary_industry", "secondary_industry", "confidence_score", "error"]:
        if field not in out_fields:
            out_fields.append(field)

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=out_fields, extrasaction="ignore")
        writer.writeheader()
        for result in results:
            orig = result.pop("_orig", {})
            row = {
                **orig,
                **{
                    k: result.get(k, "")
                    for k in ["primary_industry", "secondary_industry", "confidence_score", "error"]
                },
            }
            writer.writerow(row)

    print(f"Results written to {output_path}")


def run_batch_json(input_path: str, output_path: str, workers: int):
    with open(input_path, encoding="utf-8") as f:
        data = json.load(f)

    companies = [
        {
            "row_id": r["row_id"],
            "name": r["query_company"],
            "address": f"{r.get('query_city', '')}, {r.get('query_state', '')}".strip(", "),
        }
        for r in data
    ]

    print(f"Processing {len(companies)} companies with {workers} workers...")
    results = classify_batch(companies, workers=workers)

    fieldnames = ["row_id", "name", "address", "primary_industry", "secondary_industry", "confidence_score", "error"]
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(results)

    print(f"Results written to {output_path}")


def main():
    global MODEL
    parser = argparse.ArgumentParser(
        description="Classify companies into industries using a local LLM via Ollama"
    )
    parser.add_argument("--model", default=MODEL, help=f"Ollama model (default: {MODEL})")
    parser.add_argument(
        "--workers", type=int, default=4, help="Concurrent workers for batch (default: 4)"
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_single = sub.add_parser("classify", help="Classify a single company")
    p_single.add_argument("name", help="Company name")
    p_single.add_argument("--address", default="", help="Company address/location")

    p_batch = sub.add_parser("batch", help="Batch classify companies from a CSV file")
    p_batch.add_argument("input", help="Input CSV path")
    p_batch.add_argument("output", help="Output CSV path")
    p_batch.add_argument("--name-col", default="name", help="CSV column for company name (default: name)")
    p_batch.add_argument("--address-col", default="address", help="CSV column for address (default: address)")

    p_json = sub.add_parser("batch-json", help="Batch classify from plugging_matches.json")
    p_json.add_argument("input", help="Input JSON path")
    p_json.add_argument("output", help="Output CSV path")

    args = parser.parse_args()
    MODEL = args.model

    if args.cmd == "classify":
        run_single(args.name, args.address)
    elif args.cmd == "batch":
        run_batch_csv(args.input, args.output, args.name_col, args.address_col, args.workers)
    elif args.cmd == "batch-json":
        run_batch_json(args.input, args.output, args.workers)


if __name__ == "__main__":
    main()

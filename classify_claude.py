import json
import os
import anthropic

DATA_PATH = "data/plugging_matches.json"
LIMIT = 10

client = anthropic.Anthropic()

SYSTEM_PROMPT = (
    "You are a corporate data enrichment tool. "
    "Given a company name and location, return the most likely industry classifications "
    "as a JSON object with keys: primary_industry, secondary_industry, confidence_score (0.0-1.0). "
    "Use standard SIC/NAICS-style industry names. Return only the JSON object, no explanation."
)


def classify_company(name: str, city: str, state: str) -> dict:
    prompt = (
        f"Company Name: {name}\n"
        f"Location: {city}, {state}"
    )
    message = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=150,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": prompt}],
    )
    text = message.content[0].text.strip()
    # Strip markdown code fences if present
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    return json.loads(text)


def main():
    with open(DATA_PATH, encoding="utf-8") as f:
        data = json.load(f)

    records = data[:LIMIT]
    print(f"Classifying {len(records)} companies...\n")

    results = []
    for rec in records:
        name = rec["query_company"]
        city = rec.get("query_city", "")
        state = rec.get("query_state", "")
        try:
            classification = classify_company(name, city, state)
            result = {
                "row_id": rec["row_id"],
                "query_company": name,
                "query_city": city,
                "query_state": state,
                **classification,
                "error": "",
            }
        except Exception as exc:
            result = {
                "row_id": rec["row_id"],
                "query_company": name,
                "query_city": city,
                "query_state": state,
                "primary_industry": "",
                "secondary_industry": "",
                "confidence_score": "",
                "error": str(exc),
            }
        results.append(result)
        status = result.get("primary_industry") or result.get("error", "ERROR")
        print(f"  [{rec['row_id']}] {name} ({city}, {state}) => {status}")

    output_path = "data/classified_sample.json"
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

    print(f"\nResults saved to {output_path}")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()

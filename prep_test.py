import json
with open("data/plugging_matches.json") as f:
    data = json.load(f)
with open("data/test_2.json", "w") as f:
    json.dump(data[:2], f)
for r in data[:2]:
    print(r["row_id"], r["query_company"], r.get("query_city", ""), r.get("query_state", ""))

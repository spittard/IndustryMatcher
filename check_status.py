import json
d = json.load(open("data/plugging_matches_industry.json"))
blanks = [r for r in d if not r.get("primary_industry")]
errors = [r for r in d if r.get("error")]
skips = [r for r in d if r.get("primary_industry","").upper() in ("SKIP","")]
print(f"Total: {len(d)}")
print(f"Blanks/SKIP: {len(blanks)}")
print(f"Errors: {len(errors)}")
print(f"Remaining (3217-total): {3217 - len(d)}")

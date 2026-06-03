#!/usr/bin/env python3
"""
One-time migration: backfill all existing records in plugging_matches_industry.json
to the standard schema.
"""

import json
import re
import os

INPUT_FILE = "data/plugging_matches_industry.json"

_PERSONAL_NAME = re.compile(r"^([A-Z][a-z]{2,})\s([A-Z][a-z]{2,})$")
_NON_NAME_FIRST_WORDS = {
    "north","south","east","west","central","national","global","united","american",
    "pacific","atlantic","western","eastern","southern","northern","new","old","first",
    "second","third","one","two","three","four","five","six","seven","eight","nine","ten",
    "blue","red","green","gold","silver","black","white","royal","prime","elite","pro",
    "total","ultra","pure","true","best","top","max","big","little","great","grand",
    "premier","perfect","bright","clear","smart","fast","free","open","wide","deep",
    "vip","ace","bay","lake","hill","peak","rock","oak","pine","cedar","maple",
    "sunrise","sunset","horizon","summit","valley","ridge","creek","river","spring",
    "heritage","legacy","vision","mission","venture","capital","digital","cyber",
    "private","public","general","special","corporate","executive","senior","junior",
    "annual","monthly","weekly","virtual","online","regional","local","state",
}
_BOOKING_CODE = re.compile(r"(pro-ven/|\d{6,}/|/\d{4,}/|^rfp\s*#?\s*\d+)", re.IGNORECASE)
_EVENT_WORDS = re.compile(
    r"\b(conference|convention|summit|symposium|congress|seminar|workshop|"
    r"webinar|forum|expo|gala|ceremony|retreat|annual\s+meeting|offsite|"
    r"room\s+block|board\s+meeting|kickoff|kick.off|award|awards|celebration|"
    r"banquet|reunion|fundraiser|trade\s+show|tradeshow|hackathon|prom|graduation)\b",
    re.IGNORECASE
)
_YEAR_CODE = re.compile(r"\b20(2[4-9]|3\d)\b")
_UNCLASSIFIABLE = {"n/a","not determinable","information not available",
                   "insufficient information","","unclassifiable","not available"}

def infer_method(rec):
    if rec.get("error"):
        return "error"
    # already tagged
    if rec.get("fast_tracked"):
        ft = rec["fast_tracked"].lower()
        if "event" in ft:
            return "auto_event"
        if "personal" in ft:
            return "personal_name"
    if rec.get("classification_method"):
        return rec["classification_method"]
    # infer from name
    name = rec.get("query_company", "")
    if _BOOKING_CODE.search(name):
        return "auto_event"
    m = _PERSONAL_NAME.match(name.strip())
    if m and m.group(1).lower() not in _NON_NAME_FIRST_WORDS:
        return "personal_name"
    has_event = bool(_EVENT_WORDS.search(name))
    has_year = bool(_YEAR_CODE.search(name))
    if has_event and (has_year or len(name) < 60):
        return "auto_event"
    return "llm"

def normalize_confidence(c):
    if c is None:
        return 0.0
    try:
        c = float(c)
    except (TypeError, ValueError):
        return 0.0
    if c < 0:
        return 0.0
    if c > 1.0:
        c = round(c / 100, 4)
    return round(min(1.0, max(0.0, c)), 4)

def build_flags(rec, method, conf):
    flags = []
    if rec.get("error"):
        flags.append("ERROR")
        return flags
    primary = (rec.get("primary_industry") or "").strip()
    if primary.lower() in _UNCLASSIFIABLE:
        flags.append("UNCLASSIFIABLE")
    if any(ord(c) > 127 for c in primary):
        flags.append("NON_ENGLISH")
    if conf < 0.75 and method == "llm" and "UNCLASSIFIABLE" not in flags:
        flags.append("LOW_CONFIDENCE")
    if method == "auto_event":
        flags.append("AUTO_EVENT")
    if method == "personal_name":
        flags.append("PERSONAL_NAME")
    return flags

def migrate(rec):
    conf = normalize_confidence(rec.get("confidence_score"))
    method = infer_method(rec)
    flags = build_flags(rec, method, conf)
    primary = (rec.get("primary_industry") or "").strip()
    return {
        "row_id": rec["row_id"],
        "query_company": rec.get("query_company", ""),
        "query_city": rec.get("query_city", ""),
        "query_state": rec.get("query_state", ""),
        "primary_industry": primary,
        "secondary_industry": (rec.get("secondary_industry") or "").strip(),
        "confidence_score": conf,
        "classification_method": method,
        "flags": flags,
        "error": rec.get("error", ""),
    }

def main():
    if not os.path.exists(INPUT_FILE):
        print(f"Not found: {INPUT_FILE}")
        return

    with open(INPUT_FILE) as f:
        records = json.load(f)

    migrated = [migrate(r) for r in records]

    # stats
    methods = {}
    for r in migrated:
        m = r["classification_method"]
        methods[m] = methods.get(m, 0) + 1

    all_flags = {}
    for r in migrated:
        for f in r["flags"]:
            all_flags[f] = all_flags.get(f, 0) + 1

    print(f"Migrated {len(migrated)} records")
    print(f"\nClassification methods:")
    for m, c in sorted(methods.items(), key=lambda x: -x[1]):
        print(f"  {m:<20} {c:>5}")
    print(f"\nFlags:")
    for f, c in sorted(all_flags.items(), key=lambda x: -x[1]):
        print(f"  {f:<25} {c:>5}")

    with open(INPUT_FILE, "w") as f:
        json.dump(migrated, f, indent=2)

    print(f"\nWritten back to {INPUT_FILE}")

if __name__ == "__main__":
    main()

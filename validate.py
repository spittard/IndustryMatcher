#!/usr/bin/env python3
"""
Validation pipeline for plugging_matches_industry.json
Runs against live or completed output — safe to run while classify is still going.
"""

import json
import re
import os
from collections import Counter, defaultdict

INPUT_FILE = "data/plugging_matches_industry.json"
REPORT_FILE = "data/validation_report.json"
RERUN_FILE = "data/rerun_candidates.json"
TAXONOMY_FILE = "data/taxonomy_normalized.json"

# ── Ground truth: known companies with unambiguous industries ─────────────────
GROUND_TRUTH = {
    "Snap Inc": "Technology",
    "ServiceNow, Inc.": "Information Technology Services",
    "Siemens Mobility Limited": "Transportation Equipment",
    "VistaJet Ltd.": "Air Transportation",
    "Spectrum/Charter Communications": "Telecommunications",
    "Peloton": "Consumer Goods",
    "REI-Recreational Equipment Incorporated": "Retail Trade",
    "Schneider Electirc": "Electrical Equipment Manufacturing",
    "Southern Power Company": "Electric Utility",
    "VNGR Beverage, LLC. (poppi)": "Beverage Manufacturing",
    "Whitmore Manufacturing LLC": "Manufacturing",
    "Pacific West Builders": "Construction",
    "Speedway Motorsports Inc SMI": "Sports / Auto Racing",
    "Skoll Foundation": "Nonprofit Organization",
    "Zero79 Foundation": "Nonprofit Organization",
    "Xeris Pharmaceuticals": "Pharmaceuticals",
    "Pearl Behavioral Health Services": "Health Care",
    "San Francisco University High School": "Education",
    "SDSU School of Public Affairs": "Education",
    "San Lorenzo Unified School District": "Education",
    "Watco Companies": "Transportation and Logistics",
    "Wood Partners": "Real Estate",
    "709th Airlift Squadron": "Military",
    "SPARTAN INSURANCE, LTD": "Insurance",
    "WPBF Media": "Broadcasting",
    "Western Orchard Group": "Agriculture",
    "Procore Technologies, Inc. - Carpinteria": "Information Technology",
    "Wise Snacks": "Food Manufacturing",
    "Orion Financial": "Finance",
    "Printing Packaging & Production Workers": "Labor Union",
    "SWM/Pharma US/Southern USA": "Pharmaceuticals",
    "Precision Neuroscience Corp": "Health Care",
    "OhioHealth Grant Family Medicine": "Health Care",
}

# ── Taxonomy normalization map ────────────────────────────────────────────────
# Maps variant labels → canonical label
TAXONOMY_MAP = {
    # Health care variants
    "health care and social assistance": "Healthcare",
    "health care services": "Healthcare",
    "healthcare and social assistance": "Healthcare",
    "health care": "Healthcare",
    "health care technology": "Healthcare Technology",
    # Education variants
    "educational services": "Education",
    "education services": "Education",
    "education": "Education",
    # IT variants
    "information technology services": "Information Technology",
    "computer systems design and related services": "Information Technology",
    "software and computer services": "Information Technology",
    "software publishers": "Information Technology",
    "software and it services": "Information Technology",
    "technology": "Information Technology",
    "technology services": "Information Technology",
    # Finance variants
    "finance and insurance": "Finance & Insurance",
    "financial services": "Finance & Insurance",
    "finance": "Finance & Insurance",
    "investment management, activities related to real estate": "Finance & Insurance",
    # Nonprofit variants
    "nonprofit organization": "Nonprofit",
    "nonprofit organizations": "Nonprofit",
    "non-profit organization": "Nonprofit",
    # Government variants
    "government administration": "Government",
    "public administration": "Government",
    # Travel variants
    "travel and tourism": "Travel & Tourism",
    "travel agencies": "Travel & Tourism",
    "travel and leisure": "Travel & Tourism",
    "travel and leisure services": "Travel & Tourism",
    "travel services": "Travel & Tourism",
    "tourism and hospitality": "Travel & Tourism",
    "tourism and recreation": "Travel & Tourism",
    "hospitality and tourism": "Travel & Tourism",
    "accommodation and food services": "Hospitality",
    "hospitality and leisure": "Travel & Tourism",
    # Real estate variants
    "real estate": "Real Estate",
    "real estate services": "Real Estate",
    "real estate investment & development": "Real Estate",
    "real estate rental and leasing": "Real Estate",
    # Manufacturing variants
    "manufacturing": "Manufacturing",
    "food manufacturing": "Food Manufacturing",
    "pharmaceutical manufacturing": "Pharmaceuticals",
    "pharmaceuticals": "Pharmaceuticals",
    "beverage manufacturing": "Food Manufacturing",
    "apparel manufacturing": "Manufacturing",
    # Religious variants
    "religious organizations": "Religious Organizations",
    "religion and": "Religious Organizations",
    # Wholesale trade — keep as-is but flag for review
    "wholesale trade": "Wholesale Trade (review)",
    "wholesale trade - nondurable goods": "Wholesale Trade (review)",
    # Unclassifiable
    "n/a": "UNCLASSIFIABLE",
    "not determinable": "UNCLASSIFIABLE",
    "information not available": "UNCLASSIFIABLE",
    "information not available.": "UNCLASSIFIABLE",
    "insufficient information": "UNCLASSIFIABLE",
    "": "UNCLASSIFIABLE",
}

# ── Reject criteria ───────────────────────────────────────────────────────────
BOOKING_CODE_PATTERNS = [
    r"^pro-ven/",
    r"^\d{6,}/",
    r"/\d{4,}/",
    r"^rfp\s*#?\s*\d+",
    r"\d{4}-\d{4}",   # year range codes
]

PERSONAL_NAME_PATTERN = re.compile(
    r"^[A-Z][a-z]+\s+[A-Z][a-z]+$"  # "Firstname Lastname" with no other tokens
)

NON_ASCII_PATTERN = re.compile(r"[^\x00-\x7F]")

UNCLASSIFIABLE_VALUES = {
    "n/a", "not determinable", "information not available",
    "insufficient information", "", "unclassifiable",
}

def normalize_confidence(c):
    if c is None:
        return 0.0
    if c > 1.0:
        return round(c / 100, 4)
    return c

def normalize_industry(label):
    if label is None:
        return "UNCLASSIFIABLE"
    key = label.strip().lower()
    return TAXONOMY_MAP.get(key, label.strip())

def is_booking_code(name):
    name_lower = name.lower()
    for pattern in BOOKING_CODE_PATTERNS:
        if re.search(pattern, name_lower):
            return True
    return False

def is_personal_name(name):
    return bool(PERSONAL_NAME_PATTERN.match(name.strip()))

def has_non_ascii_classification(classification):
    return bool(NON_ASCII_PATTERN.search(classification or ""))

def flag_record(rec):
    flags = []
    name = rec.get("query_company", "")
    raw_conf = rec.get("confidence_score")
    conf = normalize_confidence(raw_conf)
    primary = rec.get("primary_industry", "") or ""
    error = rec.get("error", "")

    if error:
        flags.append("ERROR")
    if is_booking_code(name):
        flags.append("BOOKING_CODE")
    if is_personal_name(name):
        flags.append("PERSONAL_NAME")
    if primary.strip().lower() in UNCLASSIFIABLE_VALUES:
        flags.append("UNCLASSIFIABLE")
    if has_non_ascii_classification(primary):
        flags.append("NON_ENGLISH")
    if conf < 0.75 and "UNCLASSIFIABLE" not in flags:
        flags.append("LOW_CONFIDENCE")
    if raw_conf is not None and raw_conf > 1.0:
        flags.append("CONF_SCALE_ERROR")
    return flags

def score_ground_truth(results_by_name):
    hits, misses, missing = 0, 0, 0
    details = []
    for company, expected_industry in GROUND_TRUTH.items():
        # fuzzy match: check if expected category appears in actual (case-insensitive)
        matches = [r for r in results_by_name.get(company, []) if r]
        if not matches:
            missing += 1
            details.append({"company": company, "expected": expected_industry, "actual": None, "result": "MISSING"})
            continue
        actual = matches[0].get("primary_industry", "")
        exp_lower = expected_industry.lower()
        act_lower = (actual or "").lower()
        # check partial match
        match = any(word in act_lower for word in exp_lower.split() if len(word) > 3)
        if match:
            hits += 1
            details.append({"company": company, "expected": expected_industry, "actual": actual, "result": "MATCH"})
        else:
            misses += 1
            details.append({"company": company, "expected": expected_industry, "actual": actual, "result": "MISMATCH"})
    return hits, misses, missing, details

def main():
    if not os.path.exists(INPUT_FILE):
        print(f"No output file yet: {INPUT_FILE}")
        return

    with open(INPUT_FILE) as f:
        records = json.load(f)

    total = len(records)
    print(f"\n{'='*60}")
    print(f"VALIDATION REPORT — {total} records")
    print(f"{'='*60}")

    # ── normalize confidence and industry ─────────────────────────────────────
    for rec in records:
        rec["confidence_score_raw"] = rec.get("confidence_score")
        rec["confidence_score"] = normalize_confidence(rec.get("confidence_score"))
        rec["primary_industry_raw"] = rec.get("primary_industry")
        rec["primary_industry_normalized"] = normalize_industry(rec.get("primary_industry"))

    # ── flag all records ───────────────────────────────────────────────────────
    flagged = defaultdict(list)
    flag_counts = Counter()
    rerun_candidates = []

    for rec in records:
        flags = flag_record(rec)
        rec["flags"] = flags
        for f in flags:
            flag_counts[f] += 1
            flagged[f].append(rec)
        if flags:
            rerun_candidates.append(rec)

    # ── confidence stats ───────────────────────────────────────────────────────
    confs = [rec["confidence_score"] for rec in records if rec.get("confidence_score") is not None]
    avg_conf = sum(confs) / len(confs) if confs else 0
    high = sum(1 for c in confs if c >= 0.90)
    mid = sum(1 for c in confs if 0.75 <= c < 0.90)
    low = sum(1 for c in confs if c < 0.75)

    print(f"\nCONFIDENCE DISTRIBUTION")
    print(f"  Avg:          {avg_conf:.3f}")
    print(f"  High (≥0.90): {high:>5}  ({high/total*100:.1f}%)")
    print(f"  Mid  (0.75-): {mid:>5}  ({mid/total*100:.1f}%)")
    print(f"  Low  (<0.75): {low:>5}  ({low/total*100:.1f}%)")

    print(f"\nFLAG SUMMARY")
    for flag, count in sorted(flag_counts.items(), key=lambda x: -x[1]):
        print(f"  {flag:<25} {count:>5}  ({count/total*100:.1f}%)")

    print(f"\n  Total flagged: {len(rerun_candidates)} / {total}  ({len(rerun_candidates)/total*100:.1f}%)")

    # ── ground truth scoring ───────────────────────────────────────────────────
    results_by_name = defaultdict(list)
    for rec in records:
        results_by_name[rec.get("query_company", "")].append(rec)

    hits, misses, missing, gt_details = score_ground_truth(results_by_name)
    gt_total = hits + misses + missing
    print(f"\nGROUND TRUTH ACCURACY  ({gt_total} known companies)")
    print(f"  Match:   {hits:>3} / {gt_total}  ({hits/gt_total*100:.1f}%)")
    print(f"  Mismatch:{misses:>3} / {gt_total}  ({misses/gt_total*100:.1f}%)")
    print(f"  Missing: {missing:>3} / {gt_total}  (not yet processed)")

    if misses:
        print(f"\n  MISMATCHES:")
        for d in gt_details:
            if d["result"] == "MISMATCH":
                print(f"    {d['company'][:40]:40s} expected={d['expected'][:25]:25s} got={d['actual']}")

    # ── top industries ─────────────────────────────────────────────────────────
    industry_counts = Counter(rec["primary_industry_normalized"] for rec in records)
    print(f"\nTOP 15 INDUSTRIES (normalized)")
    for ind, count in industry_counts.most_common(15):
        print(f"  {ind[:45]:45s} {count:>5}  ({count/total*100:.1f}%)")

    # ── save outputs ───────────────────────────────────────────────────────────
    report = {
        "total_records": total,
        "confidence": {"avg": round(avg_conf, 4), "high": high, "mid": mid, "low": low},
        "flags": dict(flag_counts),
        "total_flagged": len(rerun_candidates),
        "ground_truth": {"hits": hits, "misses": misses, "missing": missing, "details": gt_details},
        "top_industries": dict(industry_counts.most_common(30)),
    }

    with open(REPORT_FILE, "w") as f:
        json.dump(report, f, indent=2)

    # save rerun candidates (stripped of extra keys)
    rerun_out = []
    for rec in rerun_candidates:
        rerun_out.append({
            "row_id": rec["row_id"],
            "query_company": rec["query_company"],
            "query_city": rec.get("query_city", ""),
            "query_state": rec.get("query_state", ""),
            "current_industry": rec.get("primary_industry", ""),
            "confidence": rec["confidence_score"],
            "flags": rec["flags"],
        })
    with open(RERUN_FILE, "w") as f:
        json.dump(rerun_out, f, indent=2)

    # save normalized taxonomy output
    normalized = []
    for rec in records:
        normalized.append({
            "row_id": rec["row_id"],
            "query_company": rec["query_company"],
            "query_city": rec.get("query_city", ""),
            "query_state": rec.get("query_state", ""),
            "primary_industry": rec["primary_industry_normalized"],
            "primary_industry_raw": rec.get("primary_industry_raw", ""),
            "secondary_industry": rec.get("secondary_industry", ""),
            "confidence_score": rec["confidence_score"],
            "flags": rec["flags"],
            "error": rec.get("error", ""),
        })
    with open(TAXONOMY_FILE, "w") as f:
        json.dump(normalized, f, indent=2)

    print(f"\nOUTPUT FILES")
    print(f"  {REPORT_FILE}")
    print(f"  {RERUN_FILE}  ({len(rerun_out)} records to re-run)")
    print(f"  {TAXONOMY_FILE}  (normalized output)")
    print(f"{'='*60}\n")

if __name__ == "__main__":
    main()

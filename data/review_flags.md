# Classification Review Flags
Generated from session monitoring — records needing manual review or post-processing.

---

## Unclassifiable / Event Codes (source data quality issues)
These are internal booking codes or event names, not real company names. Model correctly returned low/zero confidence.

| row_id | name | classification | confidence |
|--------|------|----------------|------------|
| 7919131 | Davidson - Investor Conference 2026 | N/A | 1.00 |
| 7919293 | Pro-ven/129389/US | Information not available | 0.00 |
| 7919453 | SAS WIRE 2026 | N/A | 0.00 |
| 7919615 | 2029 International Lion of... (event) | N/A | 0.10 — wait, this was correctly Religious Orgs 1.00, skip |
| 7919688 | 2027 SCABB ANNUAL MEETING | N/A | 0.10 |
| 7919851 | AXIS Annual April 2027 | Not Determinable | 0.00 |
| 7920014 | Pro-ven/128971/Miami | Construction | 0.50 |

---

## Likely Misclassifications
Model gave a plausible-sounding but wrong industry.

| row_id | name | classification | confidence | notes |
|--------|------|----------------|------------|-------|
| 7919298 | WallachBeth | Arts, Entertainment & Recreation | 0.75 | Capital markets / broker-dealer firm |
| 7919301 | RHM Meeting | Wholesale Trade | 0.80 | Event/conference, not wholesale |
| 7919302 | NOSAC Spring Meetin | Wholesale Trade | 0.70 | Meeting/conference |
| 7919800 | CSI TEXAS DMC | Wholesale Trade | 0.85 | DMC = Destination Management Company (events/travel) |
| 7919882 | Zhejiang CYTS MICE Co Ltd | Wholesale Trade | 0.85 | MICE = Meetings/Incentives/Conferences/Exhibitions (travel) |
| 7919787 | Rodan Energy Sales Kick Off | Wholesale Trade | 0.80 | Energy services company |
| 7919314 | Kingdom Alliance Repour and Relaxation | Wholesale Trade | 0.70 | Ambiguous, likely hospitality/wellness |
| 7919860 | PANAMORL - RIO DE JANEIRO | Real Estate | 0.75 | Likely Latin American conference/event code |

---

## Language Issues
Model responded in a non-English language.

| row_id | name | classification | confidence | notes |
|--------|------|----------------|------------|-------|
| 7919828 | Yahoo Holdings Inc | Internet信息服务 | 0.75 | Chinese output — should be "Internet Information Services" |

---

## Inconsistent Classifications (same name, different results)
| name | first result | second result | notes |
|------|-------------|---------------|-------|
| See Agency and Agent | Wholesale Trade (0.70) | Real Estate Services (0.85) | Two records with same name got different industries |

---

## Low Confidence Watch (< 0.75)
Records where model was uncertain — may need re-run with 14b model.

| row_id | name | classification | confidence |
|--------|------|----------------|------------|
| 7895262 | USSD | Telecommunications | 0.50 |
| 7919293 | Pro-ven/129389/US | Information not available | 0.00 |
| 7919453 | SAS WIRE 2026 | N/A | 0.00 |
| 7919688 | 2027 SCABB ANNUAL MEETING | N/A | 0.10 |
| 7919851 | AXIS Annual April 2027 | Not Determinable | 0.00 |
| 7919297 | WallachBeth | Arts, Entertainment & Recreation | 0.75 — boundary |
| 7919700 | SEW, Inc. | Computer Systems Design | 0.70 |
| 7919755 | Schattastrum Industries | Manufacturing | 0.75 — boundary |
| 7919914 | VeloSano | Health Care | 0.70 | Actually cancer fundraising bike ride |
| 7920014 | Pro-ven/128971/Miami | Construction | 0.50 |

---

## Confidence Normalization Issue
Some records returned confidence on 0-100 scale instead of 0-1 (e.g. `95.00` instead of `0.95`).
This affects records processed before the normalization fix was applied (~record 50).
Run a post-processing pass to divide any confidence_score > 1.0 by 100.

---

## Post-Processing Recommendations
1. Normalize confidence scores > 1.0 → divide by 100
2. Flag all records where `primary_industry` is `N/A`, `Not Determinable`, or `Information not available`
3. Flag all records where `confidence_score < 0.75`
4. Re-run flagged records with `qwen2.5:14b` for a second opinion
5. Fix Chinese-language output (`信息服务` etc.) — re-run those records
6. Review all records where company name contains `/`, numbers, or year patterns (booking codes)

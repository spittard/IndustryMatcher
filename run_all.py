#!/usr/bin/env python3
"""
Full-dataset industry classifier with live dashboard.
Saves to plugging_matches_industry.json every 10 records.
Resumes from where it left off if interrupted.
"""

import json
import os
import sys
import time
import threading
import requests
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate")
MODEL = "qwen2.5:7b"
INPUT_FILE = "data/plugging_matches.json"
OUTPUT_FILE = "data/plugging_matches_industry.json"
LOG_FILE = "data/run_all.log"
WORKERS = 8
SAVE_EVERY = 10
MAX_RETRIES = 3
RETRY_DELAY = 2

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

# ── fast pre-classifier (no LLM needed) ──────────────────────────────────────
import re

_EVENT_WORDS = re.compile(
    r"\b(conference|convention|summit|symposium|congress|seminar|workshop|"
    r"webinar|forum|expo|gala|ceremony|retreat|annual\s+meeting|offsite|"
    r"room\s+block|rm\s+block|room block|rm block|board\s+meeting|kickoff|kick.off|"
    r"award|awards|celebration|banquet|reunion|fundraiser|"
    r"trade\s+show|tradeshow|hackathon|prom|graduation)\b",
    re.IGNORECASE
)
_YEAR_CODE = re.compile(r"\b20(2[4-9]|3\d)\b")  # 2024-2039
_BOOKING_CODE = re.compile(r"(pro-ven/|\d{6,}/|/\d{4,}/|^rfp\s*#?\s*\d+)", re.IGNORECASE)
# Alphanumeric booking codes: 8+ char tokens with mixed letters+digits e.g. XJNZXHNB8NP, H5NKXH55PJT
_ALPHA_CODE = re.compile(r"\b[A-Z0-9]{8,}\b")
# Conservative personal name detection — only fire on known common first names
_COMMON_FIRST_NAMES = {
    "james","john","robert","michael","william","david","richard","joseph","thomas","charles",
    "christopher","daniel","matthew","anthony","mark","donald","steven","paul","andrew","joshua",
    "kenneth","kevin","brian","george","timothy","ronald","edward","jason","jeffrey","ryan",
    "jacob","gary","nicholas","eric","jonathan","stephen","larry","justin","scott","brandon",
    "benjamin","samuel","raymond","frank","gregory","frank","alexander","patrick","raymond",
    "mary","patricia","jennifer","linda","barbara","elizabeth","susan","jessica","sarah","karen",
    "lisa","nancy","betty","margaret","sandra","ashley","dorothy","kimberly","emily","donna",
    "michelle","carol","amanda","melissa","deborah","stephanie","rebecca","sharon","laura","cynthia",
    "kathleen","amy","angela","shirley","anna","brenda","pamela","emma","nicole","helen",
    "sophia","olivia","isabella","ava","mia","charlotte","sophia","olivia","harper","evelyn",
    "william","sharon","sofia","isabella","olivia","james","oliver","noah","liam","elijah",
    "sharon","bellamy","isom","hernandez","bennett","choy","dowell",  # known personal names from data
}
# Also match "Firstname M. Lastname III" style names
_PERSONAL_NAME = re.compile(r"^([A-Z][a-z]{2,})(\s[A-Z]\.)?\s([A-Z][a-z]{2,})(\s(Jr\.|Sr\.|III|II|IV))?$")

def fast_classify(name):
    """Return (primary, secondary, confidence, flag) if we can skip LLM, else None."""
    # Booking / internal codes
    if _BOOKING_CODE.search(name):
        return ("Events & Conferences", "", 0.80, "AUTO_EVENT")
    # Alphanumeric booking tokens (e.g. XJNZXHNB8NP, H5NKXH55PJT)
    if _ALPHA_CODE.search(name):
        return ("", "", 0.00, "BOOKING_CODE")
    # Pure personal name
    m = _PERSONAL_NAME.match(name.strip())
    if m and m.group(1).lower() in _COMMON_FIRST_NAMES:
        return ("", "", 0.00, "PERSONAL_NAME")
    # Also catch "Firstname T. Lastname" with middle initial
    if m and m.group(2) and m.group(3):  # has middle initial
        if m.group(1).lower() in _COMMON_FIRST_NAMES:
            return ("", "", 0.00, "PERSONAL_NAME")
    # Strong event signal: event keyword + year in same name
    has_event = bool(_EVENT_WORDS.search(name))
    has_year = bool(_YEAR_CODE.search(name))
    if has_event and has_year:
        return ("Events & Conferences", "", 0.90, "AUTO_EVENT")
    # Event keyword alone (less certain — still skip LLM)
    if has_event and len(name) < 60:
        return ("Events & Conferences", "", 0.80, "AUTO_EVENT")
    return None

# ── shared state ──────────────────────────────────────────────────────────────
lock = threading.Lock()
state = {
    "total": 0,
    "done": 0,
    "errors": 0,
    "skipped": 0,
    "confidence_sum": 0.0,
    "low_conf": 0,
    "high_conf": 0,
    "current": [],        # list of (worker_id, company_name, city_state)
    "recent": [],         # last 12 results
    "last_saved_at": 0,   # done count when last saved
    "last_saved_time": None,
    "start_time": time.time(),
    "results": {},        # row_id -> result dict
    "messages": [],       # live log lines (last 6)
}

def log(msg):
    ts = datetime.now().strftime("%H:%M:%S")
    line = f"[{ts}] {msg}"
    with lock:
        state["messages"].append(line)
        state["messages"] = state["messages"][-6:]
    with open(LOG_FILE, "a") as f:
        f.write(line + "\n")

# ── inference ─────────────────────────────────────────────────────────────────
def classify_company(row_id, name, address):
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
            resp = requests.post(OLLAMA_URL, json=payload, timeout=180)
            resp.raise_for_status()
            result = json.loads(resp.json()["response"])
            # normalize confidence to 0-1 if model returned 0-100 scale
            c = result.get("confidence_score", 0)
            if c is not None and c > 1.0:
                result["confidence_score"] = round(c / 100, 4)
            return result
        except Exception as exc:
            if attempt == MAX_RETRIES - 1:
                raise
            time.sleep(RETRY_DELAY * (attempt + 1))

# ── save ──────────────────────────────────────────────────────────────────────
def save_results():
    with lock:
        results_copy = dict(state["results"])
        done = state["done"]
    out = sorted(results_copy.values(), key=lambda r: r.get("_idx", 0))
    for r in out:
        r.pop("_idx", None)
    with open(OUTPUT_FILE, "w") as f:
        json.dump(out, f, indent=2)
    with lock:
        state["last_saved_at"] = done
        state["last_saved_time"] = time.time()
    log(f"Saved {len(out)} records → {OUTPUT_FILE}")

# ── dashboard ─────────────────────────────────────────────────────────────────
DASH_LINES = 28

def bar(pct, width=36):
    filled = int(width * pct)
    return "█" * filled + "░" * (width - filled)

def fmt_dur(seconds):
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds//60}m {seconds%60:02d}s"
    return f"{seconds//3600}h {(seconds%3600)//60:02d}m"

def truncate(s, n):
    s = str(s)
    return s if len(s) <= n else s[:n-1] + "…"

def render_dashboard():
    with lock:
        s = dict(state)
        recent = list(s["recent"])
        current = list(s["current"])
        messages = list(s["messages"])

    total = s["total"]
    done = s["done"]
    errors = s["errors"]
    skipped = s["skipped"]
    conf_sum = s["confidence_sum"]
    low_conf = s["low_conf"]
    high_conf = s["high_conf"]
    elapsed = time.time() - s["start_time"]
    last_saved_at = s["last_saved_at"]
    last_saved_time = s["last_saved_time"]

    pct = done / total if total else 0
    avg_conf = conf_sum / (done - errors) if (done - errors) > 0 else 0
    rate = done / elapsed * 60 if elapsed > 0 else 0  # rec/min
    remaining = total - done
    eta_secs = (remaining / (done / elapsed)) if done > 0 else 0
    eta_str = fmt_dur(eta_secs) if done > 0 else "calculating…"
    since_save = fmt_dur(time.time() - last_saved_time) if last_saved_time else "not yet"

    W = 68
    def row(content="", pad=True):
        if pad:
            content = content.ljust(W)[:W]
        return f"║ {content} ║"

    def div():
        return "╠" + "═" * (W + 2) + "╣"

    lines = []
    lines.append("╔" + "═" * (W + 2) + "╗")
    now = datetime.now().strftime("%H:%M:%S")
    header = f"  INDUSTRY MATCHER  ·  {now}  ·  running {fmt_dur(elapsed)}"
    lines.append(row(header.ljust(W)))
    lines.append(div())

    progress_label = f"  {done}/{total}  ({pct*100:.1f}%)  +{skipped} resumed"
    lines.append(row(f"  Progress  {bar(pct)}"))
    lines.append(row(progress_label))
    lines.append(row(f"  Rate: {rate:.1f} rec/min   ETA: {eta_str}   Elapsed: {fmt_dur(elapsed)}"))
    lines.append(div())

    lines.append(row("  NOW PROCESSING"))
    if current:
        for wid, name, loc in current[:WORKERS]:
            lines.append(row(f"  [{wid}] {truncate(name, 30):30s}  {truncate(loc, 22)}"))
    else:
        lines.append(row("  (starting up…)"))
    # pad to fixed height (WORKERS rows)
    for _ in range(WORKERS - max(len(current), 1)):
        lines.append(row(""))
    lines.append(div())

    lines.append(row(f"  STATS"))
    lines.append(row(f"  Done: {done}   Errors: {errors}   Avg confidence: {avg_conf:.3f}"))
    lines.append(row(f"  High conf (≥0.90): {high_conf}   Low conf (<0.75): {low_conf}"))
    lines.append(row(f"  Last save: record {last_saved_at}  ({since_save} ago)"))
    lines.append(div())

    lines.append(row("  RECENT RESULTS"))
    for r in (recent[-8:]):
        icon = "✓" if not r.get("error") else "✗"
        conf = f"{r.get('confidence_score', 0):.2f}" if not r.get("error") else "ERR "
        ind = truncate(r.get("primary_industry", r.get("error", "")), 24)
        name = truncate(r.get("name", ""), 26)
        lines.append(row(f"  {icon} {name:26s}  {ind:24s}  {conf}"))
    # pad to 8 rows
    for _ in range(8 - len(recent[-8:])):
        lines.append(row(""))
    lines.append(div())

    lines.append(row("  LOG"))
    for m in (messages[-4:]):
        lines.append(row(f"  {truncate(m, W-2)}"))
    for _ in range(4 - len(messages[-4:])):
        lines.append(row(""))

    lines.append("╚" + "═" * (W + 2) + "╝")
    return lines

_last_line_count = 0

def draw():
    global _last_line_count
    lines = render_dashboard()
    # move cursor up to overwrite previous dashboard
    if _last_line_count:
        sys.stdout.write(f"\033[{_last_line_count}A\033[J")
    sys.stdout.write("\n".join(lines) + "\n")
    sys.stdout.flush()
    _last_line_count = len(lines)

def dashboard_loop(stop_event):
    while not stop_event.is_set():
        draw()
        time.sleep(2)
    draw()  # final render

# ── worker ────────────────────────────────────────────────────────────────────
def process(idx, rec):
    row_id = rec["row_id"]
    name = rec["query_company"]
    city = rec.get("query_city", "")
    state_code = rec.get("query_state", "")
    address = f"{city}, {state_code}".strip(", ")
    loc = f"{city}, {state_code}".strip(", ")

    worker_entry = (row_id, name, loc)
    with lock:
        state["current"].append(worker_entry)

    t0 = time.time()
    try:
        fast = fast_classify(name)
        if fast:
            primary, secondary, conf, flag = fast
            classification = {"primary_industry": primary, "secondary_industry": secondary, "confidence_score": conf}
            elapsed_rec = time.time() - t0
            fast_flag = flag
            method = flag.lower()
        else:
            classification = classify_company(row_id, name, address)
            elapsed_rec = time.time() - t0
            fast_flag = None
            method = "llm"
        # normalize confidence to 0-1
        raw_conf = classification.get("confidence_score", 0) or 0
        if raw_conf > 1.0:
            raw_conf = round(raw_conf / 100, 4)
        conf = max(0.0, min(1.0, raw_conf))
        # build flags
        rec_flags = []
        if conf < 0.75 and method == "llm":
            rec_flags.append("LOW_CONFIDENCE")
        primary = classification.get("primary_industry") or ""
        if primary.strip().lower() in {"n/a","not determinable","information not available","insufficient information",""}:
            rec_flags.append("UNCLASSIFIABLE")
        if any(ord(c) > 127 for c in primary):
            rec_flags.append("NON_ENGLISH")
        result = {
            "row_id": row_id,
            "query_company": name,
            "query_city": city,
            "query_state": state_code,
            "primary_industry": primary,
            "secondary_industry": classification.get("secondary_industry") or "",
            "confidence_score": conf,
            "classification_method": method,
            "flags": rec_flags,
            "error": "",
            "_idx": idx,
        }
        with lock:
            state["done"] += 1
            state["confidence_sum"] += conf
            if conf >= 0.90:
                state["high_conf"] += 1
            elif conf < 0.75:
                state["low_conf"] += 1
            state["recent"].append({**result, "name": name})
            state["recent"] = state["recent"][-20:]
        prefix = f"FAST[{fast_flag}]" if fast_flag else "OK  "
        log(f"{prefix} [{row_id}] {name[:40]} → {primary or 'SKIP'} ({conf:.2f}) {elapsed_rec:.1f}s")
    except Exception as exc:
        result = {
            "row_id": row_id,
            "query_company": name,
            "query_city": city,
            "query_state": state_code,
            "primary_industry": "",
            "secondary_industry": "",
            "confidence_score": 0.0,
            "classification_method": "error",
            "flags": ["ERROR"],
            "error": str(exc),
            "_idx": idx,
        }
        with lock:
            state["done"] += 1
            state["errors"] += 1
            state["recent"].append({**result, "name": name})
            state["recent"] = state["recent"][-20:]
        log(f"ERR [{row_id}] {name[:40]} — {str(exc)[:60]}")

    with lock:
        state["results"][row_id] = result
        state["current"] = [e for e in state["current"] if e != worker_entry]
        done_now = state["done"]

    if done_now % SAVE_EVERY == 0:
        save_results()

    return result

# ── main ──────────────────────────────────────────────────────────────────────
def main():
    with open(INPUT_FILE) as f:
        data = json.load(f)

    # resume: load any existing output
    already_done = {}
    if os.path.exists(OUTPUT_FILE):
        try:
            with open(OUTPUT_FILE) as f:
                existing = json.load(f)
            already_done = {r["row_id"]: r for r in existing}
        except Exception:
            pass

    # also re-run records that got a blank primary_industry (bad fast-classify result)
    def needs_rerun(rid):
        if rid not in already_done:
            return True
        r = already_done[rid]
        return r.get("primary_industry", "") == "" and not r.get("error")
    todo = [(i, rec) for i, rec in enumerate(data) if needs_rerun(rec["row_id"])]

    with lock:
        state["total"] = len(data)
        state["done"] = len(already_done)
        state["skipped"] = len(already_done)
        # seed results with existing
        for rid, r in already_done.items():
            state["results"][rid] = r
        conf_vals = [r.get("confidence_score") for r in already_done.values() if r.get("confidence_score")]
        state["confidence_sum"] = sum(conf_vals)
        state["high_conf"] = sum(1 for c in conf_vals if c >= 0.90)
        state["low_conf"] = sum(1 for c in conf_vals if c < 0.75)

    log(f"Starting: {len(todo)} to process, {len(already_done)} already done")

    stop_event = threading.Event()
    dash_thread = threading.Thread(target=dashboard_loop, args=(stop_event,), daemon=True)
    dash_thread.start()

    try:
        with ThreadPoolExecutor(max_workers=WORKERS) as executor:
            futures = {executor.submit(process, i, rec): rec["row_id"] for i, rec in todo}
            for future in as_completed(futures):
                try:
                    future.result()
                except Exception as exc:
                    log(f"Unhandled: {exc}")
    finally:
        save_results()
        stop_event.set()
        dash_thread.join(timeout=3)

    with lock:
        done = state["done"]
        errors = state["errors"]
        total = state["total"]
    log(f"Complete: {done}/{total} processed, {errors} errors")
    print(f"\n\nDone. {done}/{total} records. {errors} errors. Results in {OUTPUT_FILE}")

if __name__ == "__main__":
    main()

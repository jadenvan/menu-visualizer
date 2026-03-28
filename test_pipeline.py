#!/usr/bin/env python3
"""
Comprehensive Test Suite — Menu Visualizer
30 tests across parsing, search queries, image retrieval, edge cases,
end-to-end flow, and frontend integration.

Run:  MOCK_MODE=false python test_pipeline.py
"""

import os, sys, json, re, time, io, threading, string, textwrap
from pathlib import Path
from urllib.parse import quote
from difflib import SequenceMatcher
from collections import Counter

import requests
from PIL import Image

# ──────────────────────────────────────────────────────────────
# CONFIG
# ──────────────────────────────────────────────────────────────
BASE_URL = os.getenv("TEST_BASE_URL", "http://127.0.0.1:5001")
MENU_IMAGE = os.getenv("TEST_MENU_IMAGE", "uploads/menu.jpg")
WORKSPACE = Path(__file__).resolve().parent

RESULTS = {}         # test_num -> {"status": PASS/FAIL, "detail": "..."}
CACHED_DISHES = None  # parsed once, reused everywhere
CACHED_IMAGES = {}    # dish_name -> image result dict
RAW_TRANSCRIPTION = None  # from TEST 8

# ──────────────────────────────────────────────────────────────
# HELPERS
# ──────────────────────────────────────────────────────────────
def record(test_num, name, passed, detail=""):
    tag = "PASS" if passed else "FAIL"
    RESULTS[test_num] = {"name": name, "status": tag, "detail": detail}
    print(f"\n{'='*60}")
    print(f"TEST {test_num} — {name}: {tag}")
    if detail:
        for line in detail.strip().splitlines():
            print(f"  {line}")
    print(f"{'='*60}")


def ensure_dishes():
    """Parse menu once, cache for all tests."""
    global CACHED_DISHES
    if CACHED_DISHES is not None:
        return CACHED_DISHES

    menu_path = WORKSPACE / MENU_IMAGE
    if not menu_path.exists():
        print(f"[FATAL] Menu image not found: {menu_path}")
        sys.exit(1)

    print("\n>>> Uploading menu image to /upload  (this calls Gemini — may take 10-30s) …")

    # Retry with backoff if rate-limited
    resp = None
    for attempt in range(4):
        t0 = time.time()
        with open(menu_path, "rb") as f:
            resp = requests.post(f"{BASE_URL}/upload",
                                 files={"image": ("menu.jpg", f, "image/jpeg")}, timeout=120)
        elapsed = time.time() - t0
        print(f">>> /upload responded in {elapsed:.1f}s  (HTTP {resp.status_code})")
        if resp.status_code != 503:
            break
        wait = min(30 * (2 ** attempt), 120)
        print(f">>> Rate limited — retrying in {wait}s (attempt {attempt+1}/4)")
        time.sleep(wait)

    if resp.status_code != 200:
        try:
            body = resp.json()
        except Exception:
            body = resp.text
        print(f">>> Response body: {body}")
        CACHED_DISHES = []
        return CACHED_DISHES

    data = resp.json()
    CACHED_DISHES = data.get("dishes", [])
    print(f">>> Parsed {len(CACHED_DISHES)} dishes")
    return CACHED_DISHES


def ensure_image(dish):
    """Fetch dish image once, cache."""
    name = dish["name"]
    if name in CACHED_IMAGES:
        return CACHED_IMAGES[name]
    query = dish.get("search_query", name)
    resp = requests.get(f"{BASE_URL}/dish-image",
                        params={"query": query, "dish": name}, timeout=60)
    if resp.status_code == 200:
        result = resp.json()
    else:
        result = None
    CACHED_IMAGES[name] = result
    return result


def normalize(s):
    return re.sub(r"\s+", " ", s.lower().strip())


def similar(a, b, threshold=0.85):
    return SequenceMatcher(None, normalize(a), normalize(b)).ratio() >= threshold


SIZE_PATTERN = re.compile(
    r"\b(S|M|L|XL|XXL|Small|Medium|Large|Tall|Grande|Venti|"
    r"\d{1,2}\s*oz|pt|qt|half|full)\b",
    re.IGNORECASE
)

# ──────────────────────────────────────────────────────────────
# A1 : Menu Parsing Quality (Tests 1-8)
# ──────────────────────────────────────────────────────────────

def test_01_no_size_variants():
    dishes = ensure_dishes()
    failures = []
    for d in dishes:
        if SIZE_PATTERN.search(d["name"]):
            failures.append(d["name"])
    record(1, "No size variants",
           len(failures) == 0,
           f"Dishes with size indicators: {failures}" if failures else "")


def test_02_no_duplicates():
    dishes = ensure_dishes()
    names = [normalize(d["name"]) for d in dishes]
    dupes = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            if names[i] == names[j] or similar(names[i], names[j]):
                dupes.append((dishes[i]["name"], dishes[j]["name"]))
    record(2, "No duplicates",
           len(dupes) == 0,
           f"Duplicate pairs: {dupes}" if dupes else "")


def test_03_no_combos():
    dishes = ensure_dishes()
    combo_re = re.compile(r"\b\w+,\s*\w+,?\s+and\s+\w+", re.IGNORECASE)
    failures = [d["name"] for d in dishes if combo_re.search(d["name"])]
    record(3, "No combos as single items",
           len(failures) == 0,
           f"Combo-like names: {failures}" if failures else "")


def test_04_no_ocr_artifacts():
    dishes = ensure_dishes()
    issues = []
    for d in dishes:
        name = d["name"]
        # ALL-CAPS words > 2 chars
        words = name.split()
        for w in words:
            clean = re.sub(r"[^A-Za-z]", "", w)
            if len(clean) > 2 and clean == clean.upper() and clean.isalpha():
                issues.append(f"ALL-CAPS '{w}' in '{name}'")
        # trailing punctuation (except closing paren)
        if name and name[-1] in ".!;:,#*":
            issues.append(f"Trailing punct in '{name}'")
        # leading item numbers like "1." or "12."
        if re.match(r"^\d+[\.\)]\s", name):
            issues.append(f"Item number in '{name}'")
    record(4, "No raw OCR artifacts",
           len(issues) == 0,
           "\n".join(issues) if issues else "")


def test_05_reasonable_count():
    dishes = ensure_dishes()
    n = len(dishes)
    record(5, "Reasonable count (3-50)",
           3 <= n <= 50,
           f"Got {n} dishes")


VALID_CATEGORIES = {"appetizer", "main", "dessert", "drink", "side", "other"}

def test_06_required_fields():
    dishes = ensure_dishes()
    issues = []
    for i, d in enumerate(dishes):
        if not d.get("name"):
            issues.append(f"Dish {i}: empty name")
        if d.get("category") not in VALID_CATEGORIES:
            issues.append(f"Dish {i} ({d.get('name')}): bad category '{d.get('category')}'")
        if not d.get("search_query"):
            issues.append(f"Dish {i} ({d.get('name')}): empty search_query")
    record(6, "Required fields present",
           len(issues) == 0,
           "\n".join(issues) if issues else "")


PRICE_RE = re.compile(r"^\$?\d+(\.\d{1,2})?\s*(-\s*\$?\d+(\.\d{1,2})?)?$")

def test_07_price_format():
    dishes = ensure_dishes()
    issues = []
    for d in dishes:
        price = d.get("price")
        if price is None:
            continue  # null is OK
        price_str = str(price).strip()
        if not PRICE_RE.match(price_str):
            issues.append(f"'{d['name']}': price '{price_str}' doesn't match expected pattern")
    record(7, "Price format valid",
           len(issues) == 0,
           "\n".join(issues) if issues else "")


def test_08_no_hallucination():
    """Ask Gemini to transcribe raw text, compare against dish list."""
    global RAW_TRANSCRIPTION
    dishes = ensure_dishes()
    if not dishes:
        record(8, "No hallucination check",
               False, "Skipped — no dishes parsed (upstream rate limit?)")
        return
    menu_path = WORKSPACE / MENU_IMAGE

    # We call the Gemini API directly for the transcription
    try:
        from google import genai
        from google.genai import types
        from dotenv import load_dotenv
        load_dotenv(WORKSPACE / ".env")
        client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

        with open(menu_path, "rb") as f:
            img_bytes = f.read()

        # Retry with backoff for rate limiting
        resp_text = None
        for attempt in range(4):
            try:
                resp = client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=[
                        types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg"),
                        "Transcribe ALL text visible in this menu image exactly as written. Do not interpret or restructure — just output the raw text."
                    ],
                    config=types.GenerateContentConfig(temperature=0.0),
                )
                resp_text = resp.text
                break
            except Exception as e:
                err_str = str(e)
                if "429" in err_str or "RESOURCE_EXHAUSTED" in err_str:
                    wait = min(30 * (2 ** attempt), 120)
                    print(f"    [rate-limited] test_08 — waiting {wait}s (attempt {attempt+1}/4)")
                    time.sleep(wait)
                else:
                    raise
        if resp_text is None:
            record(8, "No hallucination check",
                   False, "Could not call Gemini for transcription after retries (rate limited)")
            return
        RAW_TRANSCRIPTION = resp_text
    except Exception as e:
        record(8, "No hallucination check",
               False, f"Could not call Gemini for transcription: {e}")
        return

    raw_lower = RAW_TRANSCRIPTION.lower()
    hits, misses = [], []
    for d in dishes:
        # Check if any significant word from the dish name appears in raw text
        words = [w for w in d["name"].lower().split() if len(w) > 2]
        if any(w in raw_lower for w in words):
            hits.append(d["name"])
        else:
            misses.append(d["name"])

    detail = f"Raw transcription ({len(RAW_TRANSCRIPTION)} chars):\n"
    detail += RAW_TRANSCRIPTION[:2000] + ("\n[truncated]" if len(RAW_TRANSCRIPTION) > 2000 else "")
    detail += f"\n\nMatched in transcription: {len(hits)}/{len(dishes)}"
    if misses:
        detail += f"\nNOT found in transcription (possible hallucinations): {misses}"
    # Fail if >20% hallucinated
    threshold = max(1, int(len(dishes) * 0.20))
    record(8, "No hallucination check",
           len(misses) <= threshold,
           detail)


# ──────────────────────────────────────────────────────────────
# A2 : Search Query Quality (Tests 9-11)
# ──────────────────────────────────────────────────────────────

def test_09_query_length():
    dishes = ensure_dishes()
    issues = []
    for d in dishes:
        q = d.get("search_query", "")
        wc = len(q.split())
        if wc > 10:
            issues.append(f"'{d['name']}': query has {wc} words (>10): '{q}'")
        elif wc < 2:
            issues.append(f"'{d['name']}': query has {wc} word (<2): '{q}'")
    record(9, "Query length (2-10 words)",
           len(issues) == 0,
           "\n".join(issues) if issues else "")


def test_10_query_relevance():
    dishes = ensure_dishes()
    issues = []
    for d in dishes:
        q_lower = d.get("search_query", "").lower()
        name_lower = d["name"].lower()
        # At least one significant word from the name should appear in the query
        name_words = [w for w in re.split(r"\W+", name_lower) if len(w) > 2]
        if name_words and not any(w in q_lower for w in name_words):
            issues.append(f"'{d['name']}': query '{d['search_query']}' has no name overlap")
    record(10, "Query relevance",
           len(issues) == 0,
           "\n".join(issues) if issues else "")


def test_11_query_not_raw_ocr():
    dishes = ensure_dishes()
    issues = []
    for d in dishes:
        q = d.get("search_query", "")
        # Size indicators
        if SIZE_PATTERN.search(q):
            issues.append(f"'{d['name']}': query has size indicator: '{q}'")
        # Item numbers
        if re.match(r"^\d+[\.\)]\s", q):
            issues.append(f"'{d['name']}': query starts with item number: '{q}'")
        # ALL-CAPS fragments > 2 chars
        for w in q.split():
            clean = re.sub(r"[^A-Za-z]", "", w)
            if len(clean) > 2 and clean == clean.upper() and clean.isalpha():
                issues.append(f"'{d['name']}': query ALL-CAPS word '{w}'")
    record(11, "Query not raw OCR",
           len(issues) == 0,
           "\n".join(issues) if issues else "")


# ──────────────────────────────────────────────────────────────
# A3 : Image Retrieval Quality (Tests 12-17)
# ──────────────────────────────────────────────────────────────

def fetch_all_images():
    """Pre-fetch all dish images in one pass (cached)."""
    dishes = ensure_dishes()
    for d in dishes:
        ensure_image(d)


def test_12_response_format():
    dishes = ensure_dishes()
    fetch_all_images()
    issues = []
    for d in dishes:
        img = CACHED_IMAGES.get(d["name"])
        if img is None:
            issues.append(f"'{d['name']}': no response from /dish-image")
            continue
        for field in ("image_url", "source", "attribution"):
            if field not in img:
                issues.append(f"'{d['name']}': missing '{field}'")
    record(12, "Response format (image_url/source/attribution)",
           len(issues) == 0,
           "\n".join(issues) if issues else "")


def test_13_image_loads():
    dishes = ensure_dishes()
    fetch_all_images()
    issues = []
    checked = 0
    for d in dishes:
        img = CACHED_IMAGES.get(d["name"])
        if not img or not img.get("image_url"):
            continue
        url = img["image_url"]
        if url.startswith("data:"):
            continue  # SVG placeholder — skip HTTP check
        # Resolve relative URLs
        if url.startswith("/"):
            url = BASE_URL + url
        try:
            head = requests.head(url, timeout=10, allow_redirects=True)
            ct = head.headers.get("Content-Type", "")
            if head.status_code != 200:
                issues.append(f"'{d['name']}': HEAD {url} → HTTP {head.status_code}")
            elif not ct.startswith("image/"):
                issues.append(f"'{d['name']}': content-type '{ct}' not image")
            checked += 1
        except Exception as e:
            issues.append(f"'{d['name']}': HEAD failed: {e}")
    detail = f"Checked {checked} URLs\n" + "\n".join(issues) if issues else f"Checked {checked} URLs — all OK"
    record(13, "Image loads (HTTP 200 + image content-type)",
           len(issues) == 0, detail)


def test_14_image_dimensions():
    dishes = ensure_dishes()
    fetch_all_images()
    issues = []
    checked = 0
    for d in dishes:
        img = CACHED_IMAGES.get(d["name"])
        if not img or not img.get("image_url"):
            continue
        url = img["image_url"]
        if url.startswith("data:"):
            continue
        if url.startswith("/"):
            url = BASE_URL + url
        try:
            resp = requests.get(url, timeout=15, stream=True)
            if resp.status_code != 200:
                continue
            pil_img = Image.open(io.BytesIO(resp.content))
            w, h = pil_img.size
            if w < 200 or h < 200:
                issues.append(f"'{d['name']}': {w}x{h} too small")
            checked += 1
        except Exception as e:
            issues.append(f"'{d['name']}': download/open failed: {e}")
    detail = f"Checked {checked} images\n" + ("\n".join(issues) if issues else "all >= 200x200")
    record(14, "Image dimensions >= 200x200",
           len(issues) == 0, detail)


def test_15_image_relevance():
    """Send each retrieved image back to Gemini for yes/no validation."""
    dishes = ensure_dishes()
    fetch_all_images()

    from google import genai
    from google.genai import types
    from dotenv import load_dotenv
    load_dotenv(WORKSPACE / ".env")
    client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

    yes_count = 0
    no_count = 0
    uncertain_count = 0
    skip_count = 0
    total = len(dishes)
    per_dish = []

    for d in dishes:
        img = CACHED_IMAGES.get(d["name"])
        if not img or not img.get("image_url"):
            skip_count += 1
            per_dish.append(f"  {d['name']}: SKIP (no image)")
            continue
        url = img["image_url"]
        if url.startswith("data:"):
            skip_count += 1
            per_dish.append(f"  {d['name']}: SKIP (placeholder)")
            continue
        if url.startswith("/"):
            url = BASE_URL + url
        try:
            img_resp = requests.get(url, timeout=15)
            if img_resp.status_code != 200:
                skip_count += 1
                per_dish.append(f"  {d['name']}: SKIP (download failed)")
                continue
            img_bytes = img_resp.content
            mime = img_resp.headers.get("Content-Type", "image/jpeg")
            if ";" in mime:
                mime = mime.split(";")[0].strip()

            # Retry loop for rate limiting
            verdict = None
            for attempt in range(4):
                try:
                    answer = client.models.generate_content(
                        model="gemini-2.5-flash",
                        contents=[
                            types.Part.from_bytes(data=img_bytes, mime_type=mime),
                            f"Does this image show {d['name']}? Reply with ONLY 'yes', 'no', or 'uncertain'."
                        ],
                        config=types.GenerateContentConfig(temperature=0.0),
                    )
                    verdict = answer.text.strip().lower().rstrip(".")
                    break
                except Exception as e:
                    err_str = str(e)
                    if "429" in err_str or "RESOURCE_EXHAUSTED" in err_str:
                        # Parse retry delay from error or use exponential backoff
                        wait = min(15 * (2 ** attempt), 65)
                        print(f"    [rate-limited] {d['name']} — waiting {wait}s (attempt {attempt+1}/4)")
                        time.sleep(wait)
                    else:
                        raise

            if verdict is None:
                skip_count += 1
                per_dish.append(f"  {d['name']}: SKIP (rate-limited after retries)")
                continue

            if "yes" in verdict:
                yes_count += 1
                per_dish.append(f"  {d['name']}: YES")
            elif "no" in verdict:
                no_count += 1
                per_dish.append(f"  {d['name']}: NO  (source: {img.get('source')})")
            else:
                uncertain_count += 1
                per_dish.append(f"  {d['name']}: UNCERTAIN ({verdict})")
            # Rate limit courtesy — stay under 5 RPM
            time.sleep(12)
        except Exception as e:
            skip_count += 1
            per_dish.append(f"  {d['name']}: ERROR ({e})")

    evaluated = yes_count + no_count + uncertain_count
    fail_rate = no_count / evaluated if evaluated else 0
    detail = "\n".join(per_dish)
    detail += f"\n\nSummary: {yes_count} yes, {no_count} no, {uncertain_count} uncertain, {skip_count} skipped"
    detail += f"\nRelevance score: {yes_count}/{evaluated} ({100*yes_count/evaluated:.0f}%)" if evaluated else ""
    record(15, "Image relevance (AI validation, <=30% 'no')",
           fail_rate <= 0.30, detail)


def test_16_no_placeholder_overuse():
    dishes = ensure_dishes()
    fetch_all_images()
    placeholder_count = sum(
        1 for d in dishes
        if (CACHED_IMAGES.get(d["name"]) or {}).get("source") == "placeholder"
        or (CACHED_IMAGES.get(d["name"]) or {}).get("image_url", "").startswith("data:")
    )
    total = len(dishes)
    pct = placeholder_count / total if total else 0
    record(16, "No placeholder overuse (<=20%)",
           pct <= 0.20,
           f"{placeholder_count}/{total} = {100*pct:.0f}% placeholders")


def test_17_source_distribution():
    dishes = ensure_dishes()
    fetch_all_images()
    sources = Counter()
    for d in dishes:
        img = CACHED_IMAGES.get(d["name"])
        src = (img or {}).get("source", "missing")
        sources[src] += 1
    detail = "\n".join(f"  {k}: {v}" for k, v in sources.most_common())
    # This is informational — always passes
    record(17, "Source distribution (info)",
           True, detail)


# ──────────────────────────────────────────────────────────────
# A4 : Edge Case Tests (Tests 18-24)
# ──────────────────────────────────────────────────────────────

def test_18_non_food_image():
    """Upload a solid-color PNG (not a menu). Should error or return empty."""
    img = Image.new("RGB", (100, 100), color=(0, 128, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)

    # Retry up to 3 times if rate-limited
    resp = None
    for attempt in range(3):
        buf.seek(0)
        resp = requests.post(f"{BASE_URL}/upload",
                             files={"image": ("blue_square.png", buf, "image/png")},
                             timeout=120)
        if resp.status_code != 503:
            break
        wait = 30 * (attempt + 1)
        print(f"    [rate-limited] test_18 — waiting {wait}s (attempt {attempt+1}/3)")
        time.sleep(wait)

    body = resp.json() if resp.headers.get("Content-Type", "").startswith("application/json") else {}
    dishes = body.get("dishes", [])
    ok = resp.status_code in (200, 400, 404, 503) and len(dishes) == 0
    record(18, "Non-food image → error or empty",
           ok,
           f"HTTP {resp.status_code}, dishes={len(dishes)}, body={json.dumps(body)[:300]}")


def test_19_empty_file():
    buf = io.BytesIO(b"\x00")
    resp = requests.post(f"{BASE_URL}/upload",
                         files={"image": ("tiny.jpg", buf, "image/jpeg")},
                         timeout=30)
    record(19, "Empty/tiny file \u2192 400, no crash",
           resp.status_code == 400,
           f"HTTP {resp.status_code}, body={resp.text[:200]}")


def test_20_wrong_file_type():
    buf = io.BytesIO(b"Hello, this is a text file.")
    resp = requests.post(f"{BASE_URL}/upload",
                         files={"image": ("notes.txt", buf, "text/plain")},
                         timeout=30)
    record(20, "Wrong file type (.txt) handled gracefully",
           resp.status_code == 400,
           f"HTTP {resp.status_code}, body={resp.text[:200]}")


def test_21_no_file_sent():
    resp = requests.post(f"{BASE_URL}/upload", timeout=30)
    record(21, "No file sent → 400",
           resp.status_code == 400,
           f"HTTP {resp.status_code}")


def test_22_concurrent_requests():
    dishes = ensure_dishes()
    if len(dishes) < 3:
        record(22, "Concurrent requests", True, "Skipped — fewer than 3 dishes")
        return
    errors = []

    def fetch(dish, idx):
        try:
            r = requests.get(f"{BASE_URL}/dish-image",
                             params={"query": dish["search_query"], "dish": dish["name"]},
                             timeout=60)
            if r.status_code != 200:
                errors.append(f"Dish {idx} ({dish['name']}): HTTP {r.status_code}")
        except Exception as e:
            errors.append(f"Dish {idx} ({dish['name']}): {e}")

    threads = [threading.Thread(target=fetch, args=(dishes[i], i)) for i in range(min(3, len(dishes)))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)

    record(22, "Concurrent requests (3 threads)",
           len(errors) == 0,
           "\n".join(errors) if errors else "All 3 returned 200")


def test_23_special_characters():
    resp = requests.get(f"{BASE_URL}/dish-image",
                        params={"query": "crème brûlée", "dish": "Crème Brûlée"},
                        timeout=30)
    record(23, "Special characters in dish name",
           resp.status_code == 200,
           f"HTTP {resp.status_code}")


def test_24_long_query():
    long_q = "a " * 250  # 500 chars
    resp = requests.get(f"{BASE_URL}/dish-image",
                        params={"query": long_q, "dish": "Test"},
                        timeout=30)
    record(24, "Very long query (500 chars) no crash",
           resp.status_code in (200, 400),
           f"HTTP {resp.status_code}")


# ──────────────────────────────────────────────────────────────
# A5 : End-to-End Flow (Tests 25-26)
# ──────────────────────────────────────────────────────────────

def test_25_full_pipeline_timing():
    menu_path = WORKSPACE / MENU_IMAGE
    t_start = time.time()

    # Upload — retry if rate limited
    resp = None
    for attempt in range(3):
        with open(menu_path, "rb") as f:
            resp = requests.post(f"{BASE_URL}/upload",
                                 files={"image": ("menu.jpg", f, "image/jpeg")}, timeout=120)
        if resp.status_code != 503:
            break
        wait = 30 * (attempt + 1)
        print(f"    [rate-limited] test_25 upload — waiting {wait}s (attempt {attempt+1}/3)")
        time.sleep(wait)

    t_parse = time.time() - t_start
    if resp.status_code != 200:
        record(25, "Full pipeline timing", False, f"Upload failed: HTTP {resp.status_code}")
        return
    dishes = resp.json().get("dishes", [])
    if not dishes:
        record(25, "Full pipeline timing", False, "No dishes returned")
        return

    # Fetch images
    img_times = []
    for d in dishes:
        t0 = time.time()
        requests.get(f"{BASE_URL}/dish-image",
                     params={"query": d["search_query"], "dish": d["name"]},
                     timeout=60)
        img_times.append(time.time() - t0)

    t_total = time.time() - t_start
    avg_img = sum(img_times) / len(img_times) if img_times else 0

    detail = (f"Gemini parsing: {t_parse:.1f}s\n"
              f"Average image fetch: {avg_img:.1f}s\n"
              f"Total wall time: {t_total:.1f}s\n"
              f"Dishes: {len(dishes)}")
    record(25, "Full pipeline timing",
           True,  # informational
           detail)


def test_26_response_structure():
    dishes = ensure_dishes()
    issues = []
    for i, d in enumerate(dishes):
        for field in ("name", "category", "price", "search_query"):
            if field not in d:
                issues.append(f"Dish {i}: missing '{field}'")
    record(26, "Response structure (4 fields per dish)",
           len(issues) == 0,
           "\n".join(issues) if issues else f"All {len(dishes)} dishes have name/category/price/search_query")


# ──────────────────────────────────────────────────────────────
# A6 : Frontend Integration (Tests 27-30)
# ──────────────────────────────────────────────────────────────

def test_27_static_files():
    issues = []
    for path in ("/static/css/style.css", "/static/js/script.js"):
        r = requests.get(f"{BASE_URL}{path}", timeout=10)
        if r.status_code != 200:
            issues.append(f"{path} → HTTP {r.status_code}")
    record(27, "Static files served",
           len(issues) == 0,
           "\n".join(issues) if issues else "style.css and script.js both 200")


def test_28_index_page():
    r = requests.get(f"{BASE_URL}/", timeout=10)
    ok = r.status_code == 200 and "upload" in r.text.lower()
    record(28, "Index page loads with 'upload'",
           ok,
           f"HTTP {r.status_code}, contains 'upload': {'upload' in r.text.lower()}")


def test_29_js_endpoints():
    js_path = WORKSPACE / "static" / "js" / "script.js"
    js = js_path.read_text()
    issues = []
    if "/upload" not in js:
        issues.append("'/upload' endpoint not found in script.js")
    if "/dish-image" not in js:
        issues.append("'/dish-image' endpoint not found in script.js")
    # Check for bad references
    for bad in ("localhost", "flickr", "127.0.0.1"):
        if bad in js.lower():
            issues.append(f"Bad reference '{bad}' found in script.js")
    record(29, "JS has correct endpoints",
           len(issues) == 0,
           "\n".join(issues) if issues else "/upload and /dish-image present, no bad refs")


def test_30_no_dead_references():
    html_path = WORKSPACE / "templates" / "index.html"
    html = html_path.read_text()
    issues = []
    # Find local src= and href= references
    local_refs = re.findall(r'(?:src|href)=["\'](?!https?://|//|data:)([^"\']+)["\']', html)
    for ref in local_refs:
        # Strip leading /
        rel = ref.lstrip("/")
        full = WORKSPACE / rel
        if not full.exists():
            issues.append(f"Dead reference: '{ref}' → {full}")
    record(30, "No dead references in index.html",
           len(issues) == 0,
           "\n".join(issues) if issues else f"All {len(local_refs)} local references resolve")


# ──────────────────────────────────────────────────────────────
# RUNNER
# ──────────────────────────────────────────────────────────────

ALL_TESTS = [
    test_01_no_size_variants,
    test_02_no_duplicates,
    test_03_no_combos,
    test_04_no_ocr_artifacts,
    test_05_reasonable_count,
    test_06_required_fields,
    test_07_price_format,
    test_08_no_hallucination,
    test_09_query_length,
    test_10_query_relevance,
    test_11_query_not_raw_ocr,
    test_12_response_format,
    test_13_image_loads,
    test_14_image_dimensions,
    test_15_image_relevance,
    test_16_no_placeholder_overuse,
    test_17_source_distribution,
    test_18_non_food_image,
    test_19_empty_file,
    test_20_wrong_file_type,
    test_21_no_file_sent,
    test_22_concurrent_requests,
    test_23_special_characters,
    test_24_long_query,
    test_25_full_pipeline_timing,
    test_26_response_structure,
    test_27_static_files,
    test_28_index_page,
    test_29_js_endpoints,
    test_30_no_dead_references,
]


def run_single(test_fn):
    """Run one test with exception handling."""
    num = int(test_fn.__name__.split("_")[1])
    try:
        test_fn()
    except Exception as e:
        record(num, test_fn.__name__, False, f"EXCEPTION: {e}")


def print_report():
    print("\n\n" + "=" * 70)
    print("                 DIAGNOSTIC REPORT")
    print("=" * 70)

    passed = [n for n, r in sorted(RESULTS.items()) if r["status"] == "PASS"]
    failed = [n for n, r in sorted(RESULTS.items()) if r["status"] == "FAIL"]

    print("\n=== PASS ===")
    for n in passed:
        print(f"  TEST {n} — {RESULTS[n]['name']}")

    print("\n=== FAIL ===")
    for n in failed:
        r = RESULTS[n]
        print(f"\n  TEST {n} — {r['name']}")
        print(f"  EVIDENCE: {r['detail'][:500]}")

    print(f"\n=== METRICS ===")
    print(f"Total tests: {len(RESULTS)}")
    print(f"Passed: {len(passed)}")
    print(f"Failed: {len(failed)}")

    # Image relevance from test 15
    if 15 in RESULTS:
        print(f"Image relevance: {RESULTS[15]['detail'].splitlines()[-1] if RESULTS[15]['detail'] else 'N/A'}")
    # Timing from test 25
    if 25 in RESULTS:
        print(f"Timing: {RESULTS[25]['detail']}")


def main():
    # Verify server is up
    try:
        requests.get(f"{BASE_URL}/", timeout=5)
    except Exception:
        print(f"[FATAL] Cannot reach server at {BASE_URL}. Is it running?")
        sys.exit(1)

    print(f"Server reachable at {BASE_URL}")
    print(f"Menu image: {WORKSPACE / MENU_IMAGE}")
    print(f"Running {len(ALL_TESTS)} tests …\n")

    for fn in ALL_TESTS:
        run_single(fn)

    print_report()
    return RESULTS


if __name__ == "__main__":
    main()

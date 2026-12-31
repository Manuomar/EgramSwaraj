"""
gemini_pdf_parallel.py — MULTI-THREADED MULTI-PAGE PDF BATCH GEMINI API (CONCURRENT RUNNER)
========================================================================================
Concurrently processes batches of images by compiling them into PDFs and calling Gemini in parallel.
Uses a per-thread, thread-safe genai.Client (new google-genai SDK) with key/model rotation
to maximize throughput across multiple keys.

PEER TO gemini_pdf.py:
---------------------
- Compiles N images into 1 PDF to preserve ordering and uses the page_number field mapping.
- Downloads chunk images in parallel using an inner thread pool.
- Processes multiple chunks in parallel using outer threads.
- Thread-safe key/model rotation so that thread limits/blocks do not affect other threads.

HOW TO RUN:
-----------
1. Normal run (35 images per PDF/call, 5 parallel threads):
   python gemini_pdf_parallel.py -i pending_images.csv

2. Custom threads and images per call:
   python gemini_pdf_parallel.py -i pending_images_prayag.csv --images-per-call 35 --num-threads 5

3. Retry failed/skipped records:
   python gemini_pdf_parallel.py -i pending_images.csv -r --num-threads 5

4. Custom output folder:
   python gemini_pdf_parallel.py -i pending_images.csv --out-dir results/my_results --num-threads 5
"""

import os
import sys
import warnings
import logging

warnings.filterwarnings("ignore")
logging.getLogger("requests").setLevel(logging.WARNING)

import csv
import json
import re
import time
import threading
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from PIL import Image
import numpy as np

try:
    from google import genai
    from google.genai import types as genai_types
except ImportError:
    import subprocess
    print("[INIT] Installing missing dependency: google-genai...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "-U", "google-genai"])
    from google import genai
    from google.genai import types as genai_types

try:
    import cv2
except ImportError:
    cv2 = None

try:
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
except ImportError:
    fitz = None

try:
    import json_repair
except ImportError:
    import subprocess
    try:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "json-repair"])
        import json_repair
    except Exception:
        json_repair = None


# ==================== GEMINI CONFIG & CREDENTIALS ====================
GEMINI_API_KEYS = [
 ""  
]

try:
    import config as user_config
    if hasattr(user_config, "GEMINI_API_KEYS") and user_config.GEMINI_API_KEYS:
        GEMINI_API_KEYS = user_config.GEMINI_API_KEYS
except Exception:
    pass

GEMINI_MODELS = [
    #  "gemini-3-flash-preview",
    "gemini-3.5-flash",
    "gemini-3.6-flash",
]

_thread_local = threading.local()
_stop_event = threading.Event()

def _safe_sleep(seconds):
    for _ in range(int(seconds * 10)):
        if _stop_event.is_set():
            return True 
        time.sleep(0.1)
    return False
# =====================================================================


# ==================== PIPELINE CONFIG ====================
INPUT_CSV                = "pending_test.csv"
OUT_DIR                  = "./batch_results_parallel"
IMAGES_PER_CALL          = 35
DOWNLOAD_DIR             = "./downloaded_images_tmp_batch_parallel"
DOWNLOAD_TIMEOUT_SECONDS = 30
MAX_RETRIES              = 2
MAX_WORKERS              = 8  # Parallel downloads per chunk
MAX_IMAGE_DIM            = 1024
DELAY_BETWEEN_REQUESTS   = 3
MIN_CONFIDENCE           = 60
BLUR_VARIANCE_THRESHOLD  = 60.0
ENHANCE_CONTRAST         = False
PRE_DOWNLOADED_DIR       = "images"
NUM_THREADS              = 5
REQUEST_TIMEOUT_MS       = 180_000  # For large multi-page PDF calls
MAX_TIMEOUT_RETRIES_SAME_KEY = 3

CONFIDENCE_THRESHOLDS = {
    "vendor_name": 75, "payee_name": 75, "gstin": 90,
    "invoice_number": 70, "invoice_date": 80,
    "bank_account_number": 85, "ifsc_code": 85,
    "grand_total": 85, "tds": 70
}

FIELDS_TO_EXTRACT = [
    "vendor_name", "payee_name",
    "invoice_number", "invoice_date", "gstin",
    "phone_number", "bank_name", "bank_account_number", "ifsc_code",
    "subtotal", "cgst", "sgst", "igst", "gst_amount", "tds", "grand_total", "items"
]

MAIN_FIELDS = (
    ["voucher_sno", "image_classification_sno", "file_url", "classification",
     "is_success", "status_code", "error_msg", "blur_variance"]
    + FIELDS_TO_EXTRACT[:-1]
    + ["items_json"]
)
ITEMS_FIELDS = ["image_classification_sno", "voucher_sno", "item_name", "quantity", "rate", "amount"]

_write_lock    = threading.Lock()
_stats_lock    = threading.Lock()
_stats        = {"done": 0, "failed": 0}
_input_lock   = threading.Lock()
_progress_lock = threading.Lock()
_input_rows   = []
_input_fieldnames     = []
_sno_to_idx           = {}
_progress_file_handle = None
OUTPUT_CSV       = ""
OUTPUT_ITEMS_CSV = ""
PROGRESS_LOG     = ""


# ==================== INPUT / RESUME ====================

def _read_progress_log():
    status_map = {}
    if os.path.exists(PROGRESS_LOG):
        with open(PROGRESS_LOG, newline="", encoding="utf-8-sig") as f:
            for row in csv.reader(f):
                if len(row) >= 2:
                    status_map[row[0]] = row[1]
    return status_map


def load_pending_records(retry_failed=False):
    global _input_rows, _input_fieldnames, _sno_to_idx, _progress_file_handle
    with open(INPUT_CSV, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        _input_fieldnames = list(reader.fieldnames)
        _input_rows = list(reader)
    if "is_structured" not in _input_fieldnames:
        _input_fieldnames.append("is_structured")
    status_map = _read_progress_log()
    for row in _input_rows:
        row["is_structured"] = status_map.get(str(row["sno"]), row.get("is_structured") or "0")
    _sno_to_idx = {str(r["sno"]): i for i, r in enumerate(_input_rows)}

    done        = sum(1 for r in _input_rows if r["is_structured"] == "1")
    failed      = sum(1 for r in _input_rows if r["is_structured"] == "2")
    blurry      = sum(1 for r in _input_rows if r["is_structured"] == "3")
    unsupported = sum(1 for r in _input_rows if r["is_structured"] == "4")

    if retry_failed:
        pending = [r for r in _input_rows if r["is_structured"] not in ("1", "3")]
    else:
        pending = [r for r in _input_rows if r["is_structured"] not in ("1", "2", "3")]

    print(f"[INPUT] Total: {len(_input_rows)} | Done: {done} | Failed: {failed} | "
          f"Blurry: {blurry} | Unsupported: {unsupported} | Pending: {len(pending)}")
    _progress_file_handle = open(PROGRESS_LOG, "a", newline="", encoding="utf-8")
    return pending


def mark_input_status(sno, status):
    with _input_lock:
        idx = _sno_to_idx.get(str(sno))
        if idx is not None:
            _input_rows[idx]["is_structured"] = status
        csv.writer(_progress_file_handle).writerow([sno, status])
        _progress_file_handle.flush()


def sync_pending_images_csv():
    with _input_lock:
        tmp_path = INPUT_CSV + ".tmp"
        with open(tmp_path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=_input_fieldnames)
            w.writeheader()
            w.writerows(_input_rows)
        os.replace(tmp_path, INPUT_CSV)


# ==================== IMAGE UTILS & DOWNLOAD ====================

def _compute_blur_variance(pil_img):
    if cv2 is None:
        return None
    try:
        gray = np.array(pil_img.convert("L"))
        return round(float(cv2.Laplacian(gray, cv2.CV_64F).var()), 2)
    except Exception:
        return None


def _apply_contrast_enhancement(pil_img):
    if cv2 is None:
        return pil_img
    try:
        arr = np.array(pil_img.convert("RGB"))
        lab = cv2.cvtColor(arr, cv2.COLOR_RGB2LAB)
        l, a, b = cv2.split(lab)
        l = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(l)
        return Image.fromarray(cv2.cvtColor(cv2.merge((l, a, b)), cv2.COLOR_LAB2RGB))
    except Exception:
        return pil_img


def validate_and_optimize_image(temp_path, voucher_sno, max_dim=None):
    if max_dim is None:
        max_dim = MAX_IMAGE_DIM
    try:
        if temp_path.lower().endswith(".pdf"):
            if fitz is None:
                raise ImportError("PyMuPDF not installed")
            doc = fitz.open(temp_path)
            page = doc.load_page(0)
            pix = page.get_pixmap()
            mode = "RGBA" if pix.alpha else "RGB"
            img = Image.frombytes(mode, [pix.width, pix.height], pix.samples)
            doc.close()
        else:
            img = Image.open(temp_path)
            img.verify()
            img = Image.open(temp_path)

        if img.mode != "RGB":
            img = img.convert("RGB")

        blur_variance = _compute_blur_variance(img)
        if ENHANCE_CONTRAST:
            img = _apply_contrast_enhancement(img)

        w, h = img.size
        if max(w, h) > max_dim:
            scale = max_dim / max(w, h)
            img = img.resize((int(w * scale), int(h * scale)),
                             Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.ANTIALIAS)

        opt_path = os.path.join(DOWNLOAD_DIR, f"{voucher_sno}_opt.jpg")
        img.save(opt_path, "JPEG", quality=83, optimize=True) 
        img.close()
        if os.path.exists(temp_path) and os.path.abspath(temp_path) != os.path.abspath(opt_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass
        return opt_path, blur_variance
    except Exception as e:
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass
        raise ValueError(f"Image optimization failed: {e}")


def download_image_to_file(url, voucher_sno):
    if PRE_DOWNLOADED_DIR and os.path.exists(PRE_DOWNLOADED_DIR):
        for ext in [".jpg", ".jpeg", ".png", ".webp", ".bmp", ".pdf"]:
            pre_path = os.path.join(PRE_DOWNLOADED_DIR, f"{voucher_sno}{ext}")
            if os.path.exists(pre_path):
                import shutil
                temp_path = os.path.join(DOWNLOAD_DIR, f"{voucher_sno}{ext}")
                try:
                    shutil.copy(pre_path, temp_path)
                    opt_path, blur_variance = validate_and_optimize_image(temp_path, voucher_sno)
                    return opt_path, 200, blur_variance
                except Exception as e:
                    print(f"[PRE-DOWNLOAD] SNo {voucher_sno}: local validation failed: {e}")
                    return None, None, None
        print(f"[PRE-DOWNLOAD] SNo {voucher_sno}: not found in '{PRE_DOWNLOADED_DIR}'. Skipping.")
        return None, 404, None

    if not url or not url.strip():
        return None, None, None
    url = url.strip()
    parsed = urllib.parse.urlparse(url)
    ext = os.path.splitext(parsed.path)[1].lower()
    if not ext or ext not in [".jpg", ".jpeg", ".png", ".webp", ".bmp", ".pdf"]:
        ext = ".jpg"

    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0"})
    last_status = None
    for attempt in range(MAX_RETRIES + 1):
        if _stop_event.is_set():
            return None, None, None
        try:
            resp = session.get(url, timeout=DOWNLOAD_TIMEOUT_SECONDS)
            last_status = resp.status_code
            resp.raise_for_status()
            raw_ext = ".pdf" if (resp.content.startswith(b"%PDF") or ext == ".pdf") else ext
            raw_path = os.path.join(DOWNLOAD_DIR, f"{voucher_sno}_raw{raw_ext}")
            with open(raw_path, "wb") as f:
                f.write(resp.content)
            opt_path, blur_variance = validate_and_optimize_image(raw_path, voucher_sno)
            return opt_path, last_status, blur_variance
        except Exception as e:
            print(f"[DOWNLOAD] SNo {voucher_sno} attempt {attempt+1} failed: {e}")
            if attempt < MAX_RETRIES:
                if _safe_sleep(2):
                    return None, None, None
    return None, last_status, None


# ==================== IMAGES -> SINGLE PDF ====================

def images_to_pdf(pil_images, out_path):
    if not pil_images:
        raise ValueError("images_to_pdf: koi image nahi mili")
    rgb_images = [img.convert("RGB") if img.mode != "RGB" else img for img in pil_images]
    first, rest = rgb_images[0], rgb_images[1:]
    first.save(out_path, "PDF", resolution=150.0, save_all=True, append_images=rest)
    return out_path


# ==================== PROMPT ====================

def build_batch_prompt(n_pages):
    schema_dict = {
        "page_number": None,
        "self_verification_reasoning": "Brief analysis: document type, text clarity, key field locations.",
        "document_type": None
    }
    for f in FIELDS_TO_EXTRACT:
        if f == "items":
            schema_dict["items"] = [{"name": None, "quantity": None, "rate": None, "amount": None}]
        else:
            schema_dict[f] = None

    schema_dict["confidence_scores"] = {
        "vendor_name": 100, "payee_name": 100, "gstin": 100,
        "invoice_number": 100, "invoice_date": 100,
        "bank_account_number": 100, "ifsc_code": 100, "tds": 100, "grand_total": 100
    }
    schema = json.dumps(schema_dict, indent=2)

    return (
        "<instructions>\n"
        f"You will be given ONE PDF file with exactly {n_pages} pages, in order (page 1 first, "
        f"page {n_pages} last). Extract structured data from EACH page independently and return "
        f"a JSON ARRAY with EXACTLY {n_pages} objects, one per page.\n\n"

        f"CRITICAL — PAGE NUMBER FIELD: Every object MUST include a \"page_number\" field "
        f"(integer, 1-indexed) that states which PDF page that object corresponds to. This is "
        f"used downstream to map results back to the correct record, so it MUST be accurate. "
        f"Do not skip pages, do not merge two pages into one object, do not renumber pages.\n\n"

        f"CRITICAL: Output MUST be a JSON array with exactly {n_pages} objects, one per page, "
        "covering page_number 1 through "
        f"{n_pages}. Even if a page is blank or illegible, include a null-filled object for it "
        "with the correct page_number.\n\n"

        "Each object follows this schema:\n"
        f"<schema>\n{schema}\n</schema>\n\n"

        "DOCUMENT TYPE RULES:\n"
        "- 'voucher': PlanPlus pre-printed Hindi form with 'बाउचर' at top.\n"
        "- 'bill': Commercial invoice/receipt from shop or contractor.\n"
        "- 'unsupported': Measurement sheets, estimates. Still extract what you can.\n"
        "- 'illegible': >70% unreadable. All fields null, all confidence scores < 20.\n\n"

        "EXTRACTION RULES (apply to EACH page independently):\n"
        "1. vendor_name: Shop/firm name at top for BILL. For VOUCHER: 'PlanPlus' or header name.\n"
        "2. payee_name: VOUCHER: person after 'मैं'/'श्री'. BILL: entity in 'Bill To'/'Details of Receiver'.\n"
        "3. invoice_number: Serial/bill number. null if blank.\n"
        "4. invoice_date: Main date DD/MM/YYYY. NEVER swap day and month. Verify every digit.\n"
        "5. gstin: 15-char seller GSTIN only. null if partial or cut off. Never extract buyer GSTIN.\n"
        "6. bank_name, bank_account_number, ifsc_code: From bank section. Multiple: join with '|'.\n"
        "7. phone_number: Vendor phone. Multiple: join with '|'.\n"
        "8. subtotal, cgst, sgst, igst, gst_amount, tds, grand_total: Plain float numbers.\n"
        "   tds = TDS/deduction amount explicitly written. grand_total = invoice total (NOT net-after-TDS).\n"
        "9. items: List with name (English), quantity, rate, amount.\n"
        "10. confidence_scores: 90-100 clear print, 70-89 legible handwriting, 40-69 faint, 0-39 illegible.\n\n"

        "<critical_rules>\n"
        "- RETURN NULL, NEVER GUESS: Faint, blurry, cut-off, or absent values = null.\n"
        f"- EXACT ARRAY LENGTH: Exactly one object per page (1 to {n_pages}). No skipping, no merging.\n"
        "- page_number MUST be correct for every object — this is the mapping key.\n"
        "- NO MARKDOWN: Raw JSON array only. No ```json blocks.\n"
        "- DATES: DD/MM/YYYY strictly. Never swap day/month.\n"
        "- GSTIN: Never guess missing chars. null for partials.\n"
        "- MATH: Use arithmetic only to disambiguate blurry digits, never to fill blanks.\n"
        "</critical_rules>\n\n"

        f"Process all {n_pages} pages of the PDF and return a JSON array of exactly {n_pages} "
        "objects, each with a correct page_number.\n"
        "JSON:"
    )


# ==================== POST-PROCESSING ====================

_PLACEHOLDER_VALUES = {"x", "-", "—", "–", "na", "n/a", ".", "nil", "none", "null"}


def _clean_placeholder(value):
    if value is None or not isinstance(value, str):
        return value
    stripped = value.strip()
    return None if (not stripped or stripped.lower() in _PLACEHOLDER_VALUES) else value


def validate_and_fix(data):
    if not isinstance(data, dict):
        return data

    confidence_scores = data.get("confidence_scores", {})
    if isinstance(confidence_scores, dict):
        for field, score in confidence_scores.items():
            if field == "items":
                continue
            try:
                if float(score) < CONFIDENCE_THRESHOLDS.get(field, MIN_CONFIDENCE):
                    data[field] = None
            except (ValueError, TypeError):
                data[field] = None

    for tf in ("vendor_name", "payee_name", "invoice_number", "bank_name"):
        if tf in data:
            data[tf] = _clean_placeholder(data.get(tf))

    gstin = data.get("gstin")
    if gstin and isinstance(gstin, str):
        parts = [re.sub(r'[^0-9A-Z]', '', g.strip().upper()) for g in gstin.split("|")]
        valid = [g for g in parts if len(g) == 15]
        data["gstin"] = " | ".join(valid) if valid else None

    ifsc = data.get("ifsc_code")
    if ifsc and isinstance(ifsc, str):
        parts = [i.strip().upper() for i in ifsc.split("|")]
        valid = [i for i in parts if len(i) >= 8
                 and any(c.isalpha() for c in i) and any(c.isdigit() for c in i)]
        data["ifsc_code"] = " | ".join(valid) if valid else None

    acct = data.get("bank_account_number")
    if acct and isinstance(acct, str):
        parts = [re.sub(r'[^0-9A-Za-z]', '', a.strip()) for a in acct.split("|")]
        valid = [a for a in parts if 8 <= len(a) <= 20]
        data["bank_account_number"] = " | ".join(valid) if valid else None

    if data.get("document_type") == "voucher":
        current_vendor = data.get("vendor_name")
        if current_vendor and current_vendor.strip().lower() != "planplus" and not data.get("payee_name"):
            data["payee_name"] = current_vendor
        data["vendor_name"] = "PlanPlus"

    return data


def clean_amount(value):
    if value is None:
        return None
    s = str(value).strip()
    s = re.sub(r'(\d+)[=/](\d{2})\b', r'\1.\2', s)
    s = s.replace(',', '').replace('₹', '')
    s = re.sub(r'(?i)rs\.?|rupees|rp', '', s)
    s = re.sub(r'/-', '', s)
    match = re.search(r'-?\d+\.?\d*', s)
    return match.group() if match else None


def clean_extracted(data):
    amount_fields = {"subtotal", "cgst", "sgst", "igst", "gst_amount", "tds", "grand_total"}
    cleaned = {}
    for key, val in data.items():
        if key in amount_fields:
            cleaned[key] = clean_amount(val)
        elif key == "items" and isinstance(val, list):
            items = []
            for it in val:
                it = dict(it)
                for k in ("amount", "rate"):
                    if k in it:
                        it[k] = clean_amount(it[k])
                items.append(it)
            cleaned[key] = items
        else:
            cleaned[key] = val
    return cleaned


def merge_multi_bill(result):
    if isinstance(result, dict):
        return validate_and_fix(clean_extracted(result))
    if isinstance(result, list):
        bills = [b for b in result if isinstance(b, dict)]
        if not bills:
            return {}
        if len(bills) == 1:
            return validate_and_fix(clean_extracted(bills[0]))
        cleaned_bills = [validate_and_fix(clean_extracted(b)) for b in bills]
        merged = {}
        all_keys = set(k for b in cleaned_bills for k in b.keys())
        for key in all_keys:
            values = []
            for b in cleaned_bills:
                val = b.get(key)
                if key == "items":
                    values.append(json.dumps(val, ensure_ascii=False) if isinstance(val, list) and val else "[]")
                else:
                    values.append(str(val) if val is not None else "")
            merged[key] = " || ".join(values)
        if "items" in merged:
            all_items = []
            for b in cleaned_bills:
                items = b.get("items", [])
                if isinstance(items, list):
                    all_items.extend(items)
            merged["items"] = all_items
        return merged
    return validate_and_fix(clean_extracted(result)) if isinstance(result, dict) else {}


def repair_json(raw):
    raw = re.sub(r"```json|```", "", raw).strip()
    idx_bracket = raw.find("[")
    idx_brace   = raw.find("{")
    if idx_bracket != -1 and (idx_brace == -1 or idx_bracket < idx_brace):
        raw = raw[idx_bracket:]
        end = raw.rfind("]")
        if end != -1:
            raw = raw[:end + 1]
    elif idx_brace != -1:
        raw = raw[idx_brace:]
        end = raw.rfind("}")
        if end != -1:
            raw = raw[:end + 1]
    raw = re.sub(r",\s*([}\]])", r"\1", raw)
    return raw


# ==================== OUTPUT ====================

def write_result(row_out, items_rows):
    with _write_lock:
        main_exists = os.path.isfile(OUTPUT_CSV)
        with open(OUTPUT_CSV, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=MAIN_FIELDS)
            if not main_exists:
                w.writeheader()
            w.writerow(row_out)
        if items_rows:
            items_exists = os.path.isfile(OUTPUT_ITEMS_CSV)
            with open(OUTPUT_ITEMS_CSV, "a", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=ITEMS_FIELDS)
                if not items_exists:
                    w.writeheader()
                w.writerows(items_rows)


def print_progress(class_sno, ok, completed, total, t0):
    status = "[OK]" if ok else "[FAIL]"
    elapsed = time.time() - t0
    rate = completed / elapsed if elapsed > 0 else 0
    eta_min = (total - completed) / rate / 60 if rate > 0 else 0
    print(f"[{completed}/{total}] Sno {class_sno} {status}  (~{eta_min:.1f} min left)", flush=True)


# ==================== KEY/MODEL ROTATION (THREAD-SAFE) ====================

def _get_thread_client_and_model():
    if not hasattr(_thread_local, "key_idx"):
        name = threading.current_thread().name
        try:
            thread_num = int(re.search(r'\d+', name.split('_')[-1]).group())
        except Exception:
            import random
            thread_num = random.randint(0, len(GEMINI_API_KEYS) - 1)
        _thread_local.key_idx = thread_num % len(GEMINI_API_KEYS)
        _thread_local.model_idx = 0
        _thread_local.clients = {}  # key -> genai.Client isolated per thread

    key = GEMINI_API_KEYS[_thread_local.key_idx]
    model_name = GEMINI_MODELS[_thread_local.model_idx]

    if key not in _thread_local.clients:
        _thread_local.clients[key] = genai.Client(api_key=key)

    return _thread_local.clients[key], model_name


def _rotate_thread_key_or_model():
    if not hasattr(_thread_local, "key_idx"):
        _thread_local.key_idx = 0
        _thread_local.model_idx = 0
        _thread_local.clients = {}

    next_key = _thread_local.key_idx + 1
    if next_key < len(GEMINI_API_KEYS):
        _thread_local.key_idx = next_key
        print(f"[{threading.current_thread().name}] [ROTATION] Key [{_thread_local.key_idx+1}/{len(GEMINI_API_KEYS)}] "
              f"on model '{GEMINI_MODELS[_thread_local.model_idx]}'...", flush=True)
        return True

    next_model = _thread_local.model_idx + 1
    if next_model < len(GEMINI_MODELS):
        _thread_local.model_idx = next_model
        _thread_local.key_idx = 0
        print(f"[{threading.current_thread().name}] [ROTATION] All keys exhausted. Model -> '{GEMINI_MODELS[_thread_local.model_idx]}' "
              f"key [1/{len(GEMINI_API_KEYS)}]...", flush=True)
        return True

    # All keys and models exhausted. Wait and reset!
    print(f"[{threading.current_thread().name}] [ROTATION] ALL API keys AND models exhausted. Sleeping 60s to clear rate limits...", flush=True)
    if _safe_sleep(60):
        return False
    _thread_local.key_idx = 0
    _thread_local.model_idx = 0
    print(f"[{threading.current_thread().name}] [ROTATION] Resetting rotation to Key [1/{len(GEMINI_API_KEYS)}] and model '{GEMINI_MODELS[0]}'", flush=True)
    return True


def _is_timeout_error(e):
    msg = str(e)
    return ("504" in msg or "DEADLINE_EXCEEDED" in msg or "timeout" in msg.lower()
            or "timed out" in msg.lower())


def _call_gemini_thread_safe(prompt_text, pdf_bytes):
    max_attempts = len(GEMINI_API_KEYS) * len(GEMINI_MODELS) + 2 + MAX_TIMEOUT_RETRIES_SAME_KEY
    same_key_timeout_retries = 0
    for attempt in range(1, max_attempts + 1):
        if _stop_event.is_set():
            return ""
        client, model_name = _get_thread_client_and_model()
        try:
            pdf_part = genai_types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf")
            response = client.models.generate_content(
                model=model_name,
                contents=[prompt_text, pdf_part],
                config=genai_types.GenerateContentConfig(
                    http_options=genai_types.HttpOptions(timeout=REQUEST_TIMEOUT_MS)
                ),
            )
            same_key_timeout_retries = 0
            return response.text or ""
        except Exception as e:
            if _stop_event.is_set():
                return ""
            if attempt >= max_attempts:
                raise e

            if _is_timeout_error(e) and same_key_timeout_retries < MAX_TIMEOUT_RETRIES_SAME_KEY:
                same_key_timeout_retries += 1
                sleep_time = min(10 * (2 ** (same_key_timeout_retries - 1)), 60)  # 10s, 20s, 40s...
                print(f"\n[{threading.current_thread().name}] [TIMEOUT] Model '{model_name}' on Key "
                      f"[{_thread_local.key_idx+1}] timed out ({same_key_timeout_retries}/{MAX_TIMEOUT_RETRIES_SAME_KEY} "
                      f"on this key): {e}", flush=True)
                print(f"[{threading.current_thread().name}] [RETRY] Same key, waiting {sleep_time}s "
                      f"before retrying (server load/large batch)...", flush=True)
                if _safe_sleep(sleep_time):
                    return ""
                continue

            # Non-timeout error or timeout retries exhausted on key — rotate key/model
            same_key_timeout_retries = 0
            print(f"\n[{threading.current_thread().name}] [API_ERROR] Model '{model_name}' on Key [{_thread_local.key_idx+1}] failed: {e}", flush=True)
            _rotate_thread_key_or_model()
            sleep_time = 3
            print(f"[{threading.current_thread().name}] [RETRY] Waiting {sleep_time} seconds before retrying...", flush=True)
            if _safe_sleep(sleep_time):
                return ""
            continue
    raise RuntimeError("Max retry attempts reached without successful response.")


def _write_fail(record, status_code, blur_variance, error_msg, completed_offset, total_records, t0):
    if _stop_event.is_set():
        return
    class_sno   = record["sno"]
    voucher_sno = record["voucher_sno"]
    write_result({
        "voucher_sno": voucher_sno, "image_classification_sno": class_sno,
        "file_url": record["file_url"], "classification": record.get("classification", ""),
        "is_success": 0, "status_code": status_code or "", "error_msg": error_msg,
        "blur_variance": blur_variance or "", "items_json": "",
        **{f: "" for f in FIELDS_TO_EXTRACT[:-1]},
    }, [])
    with _stats_lock:
        _stats["failed"] += 1
    mark_input_status(class_sno, "2")

    with _progress_lock:
        completed_offset[0] += 1
        current_completed = completed_offset[0]
    print_progress(class_sno, False, current_completed, total_records, t0)


def process_batch_gemini(valid_inputs, completed_offset, total_records, t0):
    if _stop_event.is_set():
        return
    if not valid_inputs:
        return

    images_pil = []
    load_ok    = []
    for record, local_path, status_code, blur_variance in valid_inputs:
        try:
            img = Image.open(local_path)
            img.load()
            images_pil.append(img)
            load_ok.append(True)
        except Exception as e:
            print(f"[IMG_LOAD_ERROR] SNo {record['sno']}: {e}", flush=True)
            images_pil.append(None)
            load_ok.append(False)

    good_images  = [img for img in images_pil if img is not None]
    good_indices = [i for i, ok in enumerate(load_ok) if ok]
    n_pages      = len(good_images)

    label_str = " + ".join(
        f"Page{p+1}=SNo{valid_inputs[gi][0]['sno']}" for p, gi in enumerate(good_indices)
    )

    _get_thread_client_and_model()  # ensures _thread_local is populated
    current_key_num = _thread_local.key_idx + 1
    current_model_name = GEMINI_MODELS[_thread_local.model_idx]

    print(f"\n[{threading.current_thread().name}] [GEMINI] Batch PDF: {n_pages} pages [{label_str}] "
          f"[Key {current_key_num}/{len(GEMINI_API_KEYS)}] [Model: {current_model_name}]", flush=True)

    if not good_images:
        for record, local_path, status_code, blur_variance in valid_inputs:
            _write_fail(record, status_code, blur_variance, "Image load failed",
                        completed_offset, total_records, t0)
        return

    prompt = build_batch_prompt(n_pages)

    pdf_path = os.path.join(DOWNLOAD_DIR, f"_batch_{threading.get_ident()}_{int(time.time()*1000)}.pdf")
    try:
        images_to_pdf(good_images, pdf_path)
    except Exception as e:
        print(f"[PDF_BUILD_ERROR] Failed to build batch PDF: {e}", flush=True)
        for img in good_images:
            try:
                img.close()
            except Exception:
                pass
        raise RuntimeError(f"PDF build failed: {e}")
    finally:
        for img in good_images:
            try:
                img.close()
            except Exception:
                pass

    output_text = ""
    try:
        with open(pdf_path, "rb") as f:
            pdf_bytes = f.read()
        output_text = _call_gemini_thread_safe(prompt, pdf_bytes)
    except Exception as e:
        print(f"[BATCH_ERROR] API call failed: {e}", flush=True)
        raise e
    finally:
        try:
            if os.path.exists(pdf_path):
                os.remove(pdf_path)
        except Exception:
            pass

    # Parse JSON
    raw = repair_json(output_text)
    try:
        if json_repair is not None:
            result_list = json_repair.loads(raw)
        else:
            result_list = json.loads(raw)
    except Exception as parse_err:
        print(f"[JSON_PARSE_ERROR] Failed to parse raw response for batch [{label_str}]: {parse_err}", flush=True)
        raise parse_err

    if isinstance(result_list, dict):
        result_list = [result_list]

    if (isinstance(result_list, list) and len(result_list) == 1 and
        isinstance(result_list[0], list) and n_pages > 1):
        result_list = result_list[0]

    result_map = {}
    used_positional_fallback = 0
    for j, obj in enumerate(result_list):
        if not isinstance(obj, dict):
            continue
        page_num = obj.get("page_number")
        try:
            page_idx = int(page_num) - 1
        except (TypeError, ValueError):
            page_idx = None

        if page_idx is not None and 0 <= page_idx < n_pages and page_idx not in result_map:
            result_map[page_idx] = obj
        elif j < n_pages and j not in result_map:
            result_map[j] = obj
            used_positional_fallback += 1

    # Write results
    for i, (record, local_path, status_code, blur_variance) in enumerate(valid_inputs):
        class_sno   = record["sno"]
        voucher_sno = record["voucher_sno"]
        file_url    = record["file_url"]
        classification = record.get("classification", "")

        if not load_ok[i]:
            _write_fail(record, status_code, blur_variance, "Image load failed",
                        completed_offset, total_records, t0)
            continue

        page_idx   = good_indices.index(i)
        result_obj = result_map.get(page_idx)
        if result_obj is None:
            _write_fail(record, status_code, blur_variance,
                        "Model returned fewer results than pages sent",
                        completed_offset, total_records, t0)
            continue

        try:
            data = merge_multi_bill(result_obj)
            items_list = data.get("items", []) or []
            row_out = {
                "voucher_sno": voucher_sno, "image_classification_sno": class_sno,
                "file_url": file_url, "classification": classification,
                "is_success": 1, "status_code": status_code, "error_msg": "",
                "blur_variance": blur_variance,
                "items_json": json.dumps(items_list, ensure_ascii=False),
            }
            for f in FIELDS_TO_EXTRACT[:-1]:
                row_out[f] = data.get(f)

            items_rows = []
            for it in items_list:
                if isinstance(it, dict):
                    items_rows.append({
                        "image_classification_sno": class_sno, "voucher_sno": voucher_sno,
                        "item_name": it.get("name") or it.get("item_name") or "",
                        "quantity":  it.get("quantity") or it.get("qty") or "",
                        "rate":      it.get("rate") or "",
                        "amount":    it.get("amount") or "",
                    })

            write_result(row_out, items_rows)
            with _stats_lock:
                _stats["done"] += 1
            mark_input_status(class_sno, "1")

            with _progress_lock:
                completed_offset[0] += 1
                current_completed = completed_offset[0]
            print_progress(class_sno, True, current_completed, total_records, t0)

        except Exception as e:
            _write_fail(record, status_code, blur_variance, f"Post-process error: {e}",
                        completed_offset, total_records, t0)

    _safe_sleep(DELAY_BETWEEN_REQUESTS)


# ==================== ADAPTIVE SPLITTING ====================

def process_valid_inputs_adaptive(valid_inputs, completed_offset, total_records, t0):
    if _stop_event.is_set():
        return
    if not valid_inputs:
        return

    n = len(valid_inputs)
    try:
        process_batch_gemini(valid_inputs, completed_offset, total_records, t0)
    except Exception as e:
        # Check if we can split the chunk to process in smaller sizes
        if n > 1:
            half = n // 2
            left = valid_inputs[:half]
            right = valid_inputs[half:]
            print(f"\n[{threading.current_thread().name}] [ADAPTIVE] Batch of {n} pages failed with error: {e}. "
                  f"Splitting into sub-batches of {len(left)} and {len(right)} pages to retry...", flush=True)
            # Process sub-batches recursively
            process_valid_inputs_adaptive(left, completed_offset, total_records, t0)
            process_valid_inputs_adaptive(right, completed_offset, total_records, t0)
        else:
            # Cannot split anymore (n == 1)
            record, local_path, status_code, blur_variance = valid_inputs[0]
            print(f"\n[{threading.current_thread().name}] [ADAPTIVE] Single item SNo {record['sno']} failed "
                  f"permanently: {e}", flush=True)
            _write_fail(record, status_code, blur_variance, f"API failed on single page: {e}",
                        completed_offset, total_records, t0)


# ==================== CHUNK PROCESSING ====================

def process_chunk(chunk_records, completed_offset, total_records, t0):
    if _stop_event.is_set():
        return
    download_results = []
    
    # Download images inside chunk in parallel to speed up I/O
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        future_to_record = {
            executor.submit(download_image_to_file, r["file_url"], r["voucher_sno"]): r
            for r in chunk_records
        }
        for future in as_completed(future_to_record):
            if _stop_event.is_set():
                break
            r = future_to_record[future]
            try:
                local_path, status_code, blur_variance = future.result()
                download_results.append((r, local_path, status_code, blur_variance))
            except Exception as e:
                download_results.append((r, None, None, None))
                print(f"[DOWNLOAD_ERROR] SNo {r['voucher_sno']}: {e}", flush=True)

    # Re-align order to match inputs
    sno_order = {r["sno"]: i for i, r in enumerate(chunk_records)}
    download_results.sort(key=lambda x: sno_order.get(x[0]["sno"], 0))

    valid_inputs   = []
    invalid_inputs = []
    for r, local_path, status_code, blur_variance in download_results:
        if _stop_event.is_set():
            return
        if local_path and os.path.exists(local_path):
            valid_inputs.append((r, local_path, status_code, blur_variance))
        else:
            invalid_inputs.append((r, local_path, status_code, blur_variance))

    for r, local_path, status_code, blur_variance in invalid_inputs:
        _write_fail(r, status_code, blur_variance, "Download failed",
                    completed_offset, total_records, t0)

    if _stop_event.is_set():
        return

    if valid_inputs:
        try:
            process_valid_inputs_adaptive(valid_inputs, completed_offset, total_records, t0)
        finally:
            for _, local_path, _, _ in valid_inputs:
                try:
                    if local_path and os.path.exists(local_path):
                        os.remove(local_path)
                except Exception:
                    pass
            sync_pending_images_csv()
    else:
        sync_pending_images_csv()


# ==================== MAIN ====================

def main():
    global INPUT_CSV, OUTPUT_CSV, OUTPUT_ITEMS_CSV, PROGRESS_LOG
    global OUT_DIR, IMAGES_PER_CALL, MAX_IMAGE_DIM, DELAY_BETWEEN_REQUESTS
    global MIN_CONFIDENCE, ENHANCE_CONTRAST, BLUR_VARIANCE_THRESHOLD
    global NUM_THREADS

    if not GEMINI_API_KEYS:
        sys.exit("[FATAL] GEMINI_API_KEYS is empty. Please configure API keys first.")

    import argparse
    parser = argparse.ArgumentParser(description="Multi-threaded Batch Gemini Extractor using PDF inputs")
    parser.add_argument("--input",  "-i",  required=True,
                        help="Input pending CSV file (required)")
    parser.add_argument("--out-dir",       default="./batch_results",
                        help="Output folder for CSV files (default: ./batch_results)")
    parser.add_argument("--images-per-call", type=int, default=35,
                        help="Images combined into a single PDF per API call (default: 35)")
    parser.add_argument("--retry-failed", "-r", action="store_true",
                        help="Retry previously failed records (status 2)")
    parser.add_argument("--delay",   type=int, default=DELAY_BETWEEN_REQUESTS,
                        help="Seconds between API calls (default: 3)")
    parser.add_argument("--max-dim", type=int, default=MAX_IMAGE_DIM,
                        help="Max image dimension px (default: 1024)")
    parser.add_argument("--min-confidence", "-c", type=int, default=MIN_CONFIDENCE,
                        help="Min confidence 0-100 (default: 60)")
    parser.add_argument("--enhance-contrast", action="store_true",
                        help="Apply CLAHE contrast enhancement")
    parser.add_argument("--num-threads", "-t", type=int, default=5,
                        help="Number of concurrent batch threads (default: 5)")
    args = parser.parse_args()

    INPUT_CSV              = args.input
    OUT_DIR                = args.out_dir
    IMAGES_PER_CALL        = args.images_per_call
    DELAY_BETWEEN_REQUESTS = args.delay
    MAX_IMAGE_DIM          = args.max_dim
    MIN_CONFIDENCE         = args.min_confidence
    ENHANCE_CONTRAST       = args.enhance_contrast
    NUM_THREADS            = args.num_threads

    os.makedirs(OUT_DIR,      exist_ok=True)
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)

    base_in          = os.path.splitext(os.path.basename(INPUT_CSV))[0]
    OUTPUT_CSV       = os.path.join(OUT_DIR, f"structured_results_gemini_{base_in}.csv")
    OUTPUT_ITEMS_CSV = os.path.join(OUT_DIR, f"structured_results_items_gemini_{base_in}.csv")
    PROGRESS_LOG     = os.path.join(OUT_DIR, f"progress_log_gemini_{base_in}.csv")

    print(f"[INIT] Input CSV          : {INPUT_CSV}")
    print(f"[INIT] Output folder      : {OUT_DIR}")
    print(f"[INIT] Output CSV         : {OUTPUT_CSV}")
    print(f"[INIT] Items CSV          : {OUTPUT_ITEMS_CSV}")
    print(f"[INIT] Progress Log       : {PROGRESS_LOG}")
    print(f"[INIT] Images per PDF/call: {IMAGES_PER_CALL}")
    print(f"[INIT] Active API Keys    : {len(GEMINI_API_KEYS)}")
    print(f"[INIT] Delay between calls: {DELAY_BETWEEN_REQUESTS}s")
    print(f"[INIT] Max image dim      : {MAX_IMAGE_DIM}px")
    print(f"[INIT] Parallel threads   : {NUM_THREADS}")
    print("-" * 60)

    records = load_pending_records(retry_failed=args.retry_failed)
    if not records:
        print("[DONE] Sab records already processed hain.")
        return

    t0               = time.time()
    completed_offset = [0]

    chunks = [records[idx : idx + IMAGES_PER_CALL] for idx in range(0, len(records), IMAGES_PER_CALL)]

    print(f"\n[START] Processing {len(records)} records across {len(chunks)} chunks using {NUM_THREADS} threads...", flush=True)
    executor = ThreadPoolExecutor(max_workers=NUM_THREADS)
    try:
        futures = [
            executor.submit(process_chunk, chunk, completed_offset, len(records), t0)
            for chunk in chunks
        ]

        while any(not f.done() for f in futures):
            if _stop_event.is_set():
                break
            time.sleep(0.5)

        for future in futures:
            if future.done() and not future.cancelled():
                try:
                    future.result()
                except Exception as e:
                    print(f"[CHUNK_FATAL_ERROR] Chunk processing failed: {e}", flush=True)
    except KeyboardInterrupt:
        print("\n[INTERRUPTED] Ctrl+C detected! Saving progress and exiting immediately...", flush=True)
        _stop_event.set()
        sync_pending_images_csv()
        with _input_lock:
            if _progress_file_handle:
                try:
                    _progress_file_handle.close()
                except Exception:
                    pass
        os._exit(0)
    finally:
        sync_pending_images_csv()
        with _input_lock:
            total_done        = sum(1 for r in _input_rows if r["is_structured"] == "1")
            total_failed      = sum(1 for r in _input_rows if r["is_structured"] == "2")
            total_blurry      = sum(1 for r in _input_rows if r["is_structured"] == "3")
            total_unsupported = sum(1 for r in _input_rows if r["is_structured"] == "4")
            if _progress_file_handle:
                _progress_file_handle.close()

        try:
            executor.shutdown(wait=False)
        except Exception:
            pass

        print(f"\n[SUMMARY] This run — Done: {_stats['done']}  Failed: {_stats['failed']}")
        print(f"[SUMMARY] Overall  — Done(1): {total_done}  Failed(2): {total_failed}  "
              f"Blurry(3): {total_blurry}  Unsupported(4): {total_unsupported}")
        print(f"[SUMMARY] Output   : {OUTPUT_CSV}")
        print(f"[SUMMARY] Items    : {OUTPUT_ITEMS_CSV}")
        print(f"[SUMMARY] DB import: python import_csv_to_db.py "
              f"--main \"{OUTPUT_CSV}\" --items \"{OUTPUT_ITEMS_CSV}\"")


if __name__ == "__main__":
    main()

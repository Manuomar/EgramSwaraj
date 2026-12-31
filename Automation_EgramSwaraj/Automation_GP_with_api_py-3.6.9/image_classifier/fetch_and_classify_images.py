"""
Image Fetching and Classification Pipeline (MONTH-WISE VERSION)
================================================================
Multi-threaded processor for image downloading and classification.
District + Month filter support added.

Optimized:
  - Global ThreadPoolExecutor for downloading and classifying
  - Persistent connection pooling for database
  - Asynchronous DB queue for non-blocking inserts (Consumer-Side Batching)
  - Thread-safe PyTorch inference
"""

import os
import sys
import json
import csv
import requests
import urllib.parse
import threading
import time
from pathlib import Path
from io import BytesIO
from datetime import datetime
import traceback
import queue
from concurrent.futures import ThreadPoolExecutor, as_completed
import fitz  # PyMuPDF for PDF handling

# Add parent path to imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "DataScrap EgramSwaraj"))

import torch
import torch.nn as nn
from torchvision import transforms
from PIL import Image

try:
    import timm
except ImportError:
    print("[ERROR] timm not installed. Run: pip install timm")
    sys.exit(1)

try:
    import mysql.connector
except ImportError:
    print("[ERROR] mysql-connector-python not installed. Run: pip install mysql-connector-python")
    sys.exit(1)

# Import configs (standalone safe)
import config_pipeline as cfg  # Pipeline config

try:
    import config
    DB_CONFIG = getattr(config, "DB_CONFIG", getattr(cfg, "DB_CONFIG", None))
except Exception:
    DB_CONFIG = getattr(cfg, "DB_CONFIG", {
        "host": "localhost", "user": "root", "password": "", "database": "egram_all_data_2026_27", "port": 3306
    })

# ==================== CONFIG ====================
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PARENT_DIR = os.path.dirname(CURRENT_DIR)
MODEL_DIR = os.path.join(PARENT_DIR, "Model_to_process_img")

if os.path.exists(os.path.join(CURRENT_DIR, cfg.MODEL_PATH)):
    MODEL_PATH = os.path.join(CURRENT_DIR, cfg.MODEL_PATH)
else:
    MODEL_PATH = os.path.join(MODEL_DIR, cfg.MODEL_PATH)

if os.path.exists(os.path.join(CURRENT_DIR, cfg.LABEL_MAP_PATH)):
    LABEL_MAP_PATH = os.path.join(CURRENT_DIR, cfg.LABEL_MAP_PATH)
else:
    LABEL_MAP_PATH = os.path.join(MODEL_DIR, cfg.LABEL_MAP_PATH)

MODEL_CONFIG = {
    "name": cfg.MODEL_NAME,
    "img_size": cfg.IMG_SIZE,
    "batch_size": cfg.BATCH_SIZE,
    "dropout": cfg.DROPOUT,
}

DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
DOWNLOAD_TIMEOUT = cfg.DOWNLOAD_TIMEOUT
MAX_IMAGE_SIZE = cfg.MAX_IMAGE_SIZE
IMAGES_TO_PROCESS = cfg.IMAGES_TO_PROCESS
SOURCE_TABLE = cfg.SOURCE_TABLE
RESULTS_TABLE = cfg.RESULTS_TABLE
DATABASE = cfg.DATABASE
DISTRICT_FILTER = cfg.DISTRICT
MONTH_FILTER = cfg.MONTH
SAVE_CSV = cfg.SAVE_CSV
CSV_FILE = cfg.CSV_FILE

MAX_WORKERS = getattr(cfg, 'MAX_WORKERS', 5)
if hasattr(cfg, 'USE_THREADING') and not cfg.USE_THREADING:
    MAX_WORKERS = 1
DB_CONFIG = cfg.DB_CONFIG.copy()

# ---------------------------------------------------------
# Shared queue & thread locals
# ---------------------------------------------------------
_db_queue = queue.Queue(maxsize=MAX_WORKERS * 4)
_thread_local = threading.local()

_stats = {"db_saved": 0, "failed": 0, "empty": 0}
_stats_lock = threading.Lock()

import concurrent.futures
classifier_instance = None
batcher_instance = None

def _build_in_clause(values):
    """List of values se SQL IN clause banao."""
    escaped = [v.replace("'", "''") for v in values]
    return "(" + ", ".join(f"'{v}'" for v in escaped) + ")"

def build_where_clause():
    """District aur Month filters ke saath WHERE clause banao."""
    base = f"WHERE {cfg.BASE_WHERE_CLAUSE}"

    # District filter
    if DISTRICT_FILTER:
        if isinstance(DISTRICT_FILTER, list) and len(DISTRICT_FILTER) == 1:
            base += f" AND district = '{DISTRICT_FILTER[0]}'"
        elif isinstance(DISTRICT_FILTER, list):
            base += f" AND district IN {_build_in_clause(DISTRICT_FILTER)}"
        elif isinstance(DISTRICT_FILTER, str):
            base += f" AND district = '{DISTRICT_FILTER}'"
            
    # Except District filter
    except_district = getattr(cfg, 'EXCEPT_DISTRICT', None)
    if except_district:
        if isinstance(except_district, list) and len(except_district) == 1:
            base += f" AND district != '{except_district[0]}'"
        elif isinstance(except_district, list):
            base += f" AND district NOT IN {_build_in_clause(except_district)}"
        elif isinstance(except_district, str):
            base += f" AND district != '{except_district}'"

    # Month filter
    if MONTH_FILTER:
        if isinstance(MONTH_FILTER, list) and len(MONTH_FILTER) == 1:
            base += f" AND month = '{MONTH_FILTER[0]}'"
        elif isinstance(MONTH_FILTER, list):
            base += f" AND month IN {_build_in_clause(MONTH_FILTER)}"
        elif isinstance(MONTH_FILTER, str):
            base += f" AND month = '{MONTH_FILTER}'"

    return base

WHERE_CLAUSE = build_where_clause()

def _connect():
    return mysql.connector.connect(**DB_CONFIG)

def create_results_table():
    conn = _connect()
    cursor = conn.cursor()
    
    # Ensure referenced column 'sno' is indexed in the source table (required by MySQL for foreign keys)
    try:
        cursor.execute(f"ALTER TABLE {SOURCE_TABLE} ADD INDEX idx_{SOURCE_TABLE}_sno (sno)")
        conn.commit()
        print(f"[DB] Added index on {SOURCE_TABLE}(sno) to support foreign key reference.")
    except Exception:
        pass  # Index might already exist or table is empty
        
    # Dynamically match the data type of the referenced column 'sno'
    sno_type = "INT"
    try:
        cursor.execute(f"DESCRIBE {SOURCE_TABLE} sno")
        row = cursor.fetchone()
        if row:
            raw_type = row[1]
            sno_type = raw_type.decode() if isinstance(raw_type, bytes) else str(raw_type)
            print(f"[DB] Detected {SOURCE_TABLE}.sno data type as '{sno_type}'. Using it for foreign key match.")
    except Exception as e:
        print(f"[WARNING] Could not detect data type of {SOURCE_TABLE}.sno: {e}. Defaulting to INT.")

    create_table_query = f"""
    CREATE TABLE IF NOT EXISTS {RESULTS_TABLE} (
        sno INT AUTO_INCREMENT PRIMARY KEY,
        voucher_sno {sno_type} NOT NULL,
        district VARCHAR(100),
        block VARCHAR(100),
        village VARCHAR(100),
        village_code VARCHAR(50),
        file_url TEXT NOT NULL,
        classification VARCHAR(100),
        confidence FLOAT,
        status_code INT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE KEY uq_voucher_sno (voucher_sno),
        FOREIGN KEY (voucher_sno) REFERENCES {SOURCE_TABLE}(sno)
    )
    """
    cursor.execute(create_table_query)

    # Try to add columns/constraints if the table already existed without them
    for col_def in [
        "ALTER TABLE {} ADD COLUMN confidence FLOAT".format(RESULTS_TABLE),
        "ALTER TABLE {} ADD COLUMN status_code INT NULL".format(RESULTS_TABLE),
        # UNIQUE constraint retrofit — existing tables ke liye
        "ALTER TABLE {} ADD UNIQUE KEY uq_voucher_sno (voucher_sno)".format(RESULTS_TABLE),
    ]:
        try:
            cursor.execute(col_def)
        except Exception:
            pass  # Column/constraint already exists

    conn.commit()
    cursor.close()
    conn.close()

def _get_table_columns(conn, table_name):
    cursor = conn.cursor()
    try:
        cursor.execute(f"SHOW COLUMNS FROM {table_name}")
        cols = {r[0] for r in cursor.fetchall()}
    finally:
        cursor.close()
    return cols

def fetch_voucher_images(limit=None):
    conn = _connect()
    cols = _get_table_columns(conn, SOURCE_TABLE)
    
    district_sql = "district" if "district" in cols else "NULL AS district"
    block_sql = "block" if "block" in cols else "NULL AS block"
    village_sql = "village" if "village" in cols else "NULL AS village"
    
    if "village_code" in cols:
        vcode_sql = "village_code"
    elif "block_code" in cols:
        vcode_sql = "block_code AS village_code"
    elif "district_code" in cols:
        vcode_sql = "district_code AS village_code"
    else:
        vcode_sql = "NULL AS village_code"

    cursor = conn.cursor(dictionary=True)

    query = f"""
    SELECT sno, file_url, {district_sql}, {block_sql}, {village_sql}, {vcode_sql}
    FROM {SOURCE_TABLE}
    {WHERE_CLAUSE}
      AND (image_classified IS NULL OR image_classified = 0)
    """
    if limit:
        query += " LIMIT %s"

    try:
        if limit:
            cursor.execute(query, (limit,))
        else:
            cursor.execute(query)
        data = cursor.fetchall()
    except mysql.connector.Error as e:
        if "image_classified" in str(e).lower():
            print("[!] Tracking column 'image_classified' not found! Running migration...")
            cursor.close()
            conn.close()
            os.system("python migrate_database.py")
            conn = _connect()
            cursor = conn.cursor(dictionary=True)
            if limit:
                cursor.execute(query, (limit,))
            else:
                cursor.execute(query)
            data = cursor.fetchall()
        else:
            cursor.close()
            conn.close()
            raise

    cursor.close()
    conn.close()
    return data

def get_total_pending():
    conn = _connect()
    cursor = conn.cursor()
    query = f"""
    SELECT COUNT(*) FROM {SOURCE_TABLE}
    {WHERE_CLAUSE}
      AND (image_classified IS NULL OR image_classified = 0)
    """
    try:
        cursor.execute(query)
        total = cursor.fetchone()[0]
    except Exception:
        total = 0
    cursor.close()
    conn.close()
    return total

# ==================== BACKGROUND DB WORKER ====================

def _db_writer_worker():
    """Background thread to handle MySQL bulk inserts asynchronously."""
    print("[DB_WORKER] Started DB writer thread.")
    conn = _connect()
    cursor = conn.cursor()

    insert_query = f"""
    INSERT IGNORE INTO {RESULTS_TABLE}
    (voucher_sno, district, block, village, village_code, file_url, classification, confidence, status_code)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
    """

    update_tracking_query = f"""
    UPDATE {SOURCE_TABLE}
    SET image_classified = 1
    WHERE sno = %s
    """

    INSERT_BATCH_SIZE = 50
    batch_results = []
    batch_tracking = []
    last_flush_time = time.time()

    def flush_batch():
        nonlocal conn, cursor
        if not batch_results and not batch_tracking: return

        max_retries = 3
        for attempt in range(max_retries):
            try:
                # Attempt to ping and reconnect automatically if dropped
                try:
                    conn.ping(reconnect=True, attempts=1, delay=1)
                except:
                    pass

                if batch_results:
                    cursor.executemany(insert_query, batch_results)
                if batch_tracking:
                    cursor.executemany(update_tracking_query, batch_tracking)
                conn.commit()

                with _stats_lock:
                    _stats["db_saved"] += len(batch_results)

                # CSV Appending Logic
                if SAVE_CSV and batch_results:
                    file_exists = os.path.isfile(CSV_FILE)
                    headers = ["voucher_sno", "district", "block", "village", "village_code", "file_url", "classification", "confidence", "status_code"]
                    dict_list = [dict(zip(headers, res)) for res in batch_results]

                    with open(CSV_FILE, 'a', newline='', encoding='utf-8') as f:
                        writer = csv.DictWriter(f, fieldnames=headers)
                        if not file_exists:
                            writer.writeheader()
                        writer.writerows(dict_list)

                break  # Success! Exit retry loop
            except Exception as e:
                print(f"\n[DB_WORKER] ERROR during bulk insert (Attempt {attempt+1}/{max_retries}): {e}")
                try:
                    conn.rollback()
                except:
                    pass

                if attempt == max_retries - 1:
                    print(f"[DB_WORKER] FATAL: Failed after {max_retries} attempts. Batch lost.")
                else:
                    import time
                    time.sleep(2)
                    print("[DB_WORKER] Attempting to reconnect to DB...")
                    try:
                        cursor.close()
                        conn.close()
                    except:
                        pass
                    try:
                        conn = _connect()
                        cursor = conn.cursor()
                    except:
                        pass

        batch_results.clear()
        batch_tracking.clear()

    while True:
        item = _db_queue.get()
        if item is None:
            flush_batch()
            _db_queue.task_done()
            break

        if item == "FLUSH":
            flush_batch()
            _db_queue.task_done()
            continue

        is_success, voucher_sno, result_tuple = item

        if is_success:
            batch_results.append(result_tuple)

        # update as processed regardless of model success or failure to avoid infinite loop
        batch_tracking.append((voucher_sno,))

        if len(batch_tracking) >= INSERT_BATCH_SIZE or (time.time() - last_flush_time >= 5 and batch_tracking):
            flush_batch()
            last_flush_time = time.time()

        _db_queue.task_done()

    cursor.close()
    conn.close()
    print("[DB_WORKER] DB writer thread stopped.")

# ==================== IMAGE & MODEL LOGIC ====================

def _get_session():
    if not hasattr(_thread_local, "session"):
        s = requests.Session()
        s.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        adapter = requests.adapters.HTTPAdapter(pool_connections=1, pool_maxsize=1, max_retries=3)
        s.mount('http://', adapter)
        s.mount('https://', adapter)
        _thread_local.session = s
    return _thread_local.session

def download_image(url):
    """Image download karo. Returns (PIL.Image, http_status_code) or (None, status_code).
    status_code = actual HTTP code from server, or None if network error / no request sent.
    """
    session = _get_session()
    if not url or url.strip() == "":
        return None, None
    url = url.strip()

    max_retries = getattr(cfg, 'DOWNLOAD_RETRIES', 3)
    last_status = None

    for attempt in range(max_retries):
        try:
            response = session.get(url, timeout=DOWNLOAD_TIMEOUT, stream=True)
            last_status = response.status_code  # Actual HTTP code from API
            response.raise_for_status()  # 4xx/5xx pe exception

            content = response.content
            if len(content) > MAX_IMAGE_SIZE:
                del content
                return None, last_status

            if content.startswith(b"%PDF"):
                # Handle PDF: Extract first page as image
                doc = fitz.open(stream=content, filetype="pdf")
                if len(doc) > 0:
                    page = doc.load_page(0)
                    # Render page to an image (pixmap)
                    pix = page.get_pixmap()
                    # Convert fitz pixmap to PIL Image
                    mode = "RGBA" if pix.alpha else "RGB"
                    img = Image.frombytes(mode, [pix.width, pix.height], pix.samples)
                    img = img.convert("RGB")
                else:
                    img = None
                doc.close()

                if img is None:
                    del content
                    return None, last_status
            else:
                # Handle normal images
                img = Image.open(BytesIO(content))
                img.load()
                img = img.convert("RGB")

            del content
            del response

            return img, last_status
        except requests.exceptions.HTTPError as e:
            # Server ne response diya lekin error code (404, 500 etc.)
            last_status = e.response.status_code if e.response is not None else last_status
            if attempt < max_retries - 1:
                if last_status in (429, 502, 503, 504):
                    time.sleep(5 * (attempt + 1))
                else:
                    time.sleep(2)
            else:
                return None, last_status
        except Exception:
            # Network error, timeout etc. — no status code available
            if attempt < max_retries - 1:
                time.sleep(2)
            else:
                return None, last_status

class DynamicBatcher:
    def __init__(self, classifier, batch_size=16, timeout=0.1):
        self.classifier = classifier
        self.batch_size = batch_size
        self.timeout = timeout
        self.queue = []
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.running = True
        self.worker_thread = threading.Thread(target=self._worker, daemon=True)
        self.worker_thread.start()

    def predict(self, image):
        if image is None: return None
        future = concurrent.futures.Future()
        with self.lock:
            self.queue.append((image, future))
            if len(self.queue) >= self.batch_size:
                self.cond.notify()
        return future.result()

    def _worker(self):
        while self.running:
            batch = []
            with self.lock:
                self.cond.wait_for(lambda: len(self.queue) >= self.batch_size, timeout=self.timeout)
                if not self.queue:
                    continue
                batch = self.queue[:self.batch_size]
                self.queue = self.queue[self.batch_size:]
                
            if not batch: continue
            
            images = [item[0] for item in batch]
            futures = [item[1] for item in batch]
            try:
                results = self.classifier.predict_batch(images)
                for f, r in zip(futures, results):
                    f.set_result(r)
            except Exception as e:
                for f in futures:
                    f.set_exception(e)

class ImageClassifier:
    def __init__(self, model_path, label_map_path, device):
        self.device = device
        self.model = None
        self.label_map = None
        self.transform = None
        self.tta_transforms = []

        self._load_label_map(label_map_path)
        self._load_model(model_path)

        # Thread lock for inference (GPU safety)
        self.model_lock = threading.Lock()

    def _load_label_map(self, label_map_path):
        try:
            with open(label_map_path, 'r') as f:
                self.label_map = json.load(f)
        except Exception:
            # TODO: If retraining model with train_classifier.py, ensure dataset class folder name matches 'Muster_Roll'
            self.label_map = {"0": "Bill", "1": "Blank", "2": "Image", "3": "Muster_Roll", "4": "News Paper", "5": "Other", "6": "Screen Shot"}

        # Reverse map: class_name -> index (for Other override logic)
        self.name_to_idx = {v: int(k) for k, v in self.label_map.items()}

    def _load_model(self, model_path):
        checkpoint = torch.load(model_path, map_location=self.device)
        num_classes = checkpoint.get('num_classes', len(self.label_map))

        # Model architecture MUST match train_classifier.py build_model() exactly
        self.model = timm.create_model(MODEL_CONFIG["name"], pretrained=False, drop_rate=MODEL_CONFIG["dropout"])
        in_features = self.model.classifier.in_features
        self.model.classifier = nn.Sequential(
            nn.Dropout(MODEL_CONFIG["dropout"]),
            nn.Linear(in_features, num_classes)
        )

        # train_classifier.py saves weights under 'model_state' key
        state_dict = checkpoint.get('model_state', checkpoint)
        self.model.load_state_dict(state_dict)

        self.model = self.model.to(self.device)
        self.model.eval()

        img_size = MODEL_CONFIG["img_size"]
        _norm = transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])

        # Base transform — ALWAYS standard resize (matches original training behavior)
        # This is used in Step 1 of Selective TTA to ensure zero regressions.
        # Any image that was correctly classified before will still be correct.
        self.transform = transforms.Compose([
            transforms.Resize((img_size, img_size)),
            transforms.ToTensor(),
            _norm,
        ])

        # Build TTA transforms (only used in Step 2 for "Other"/low-conf recovery)
        # NOTE: Document images mein text hota hai — horizontal flip aur rotation
        #       text distort karte hain aur model confused hota hai.
        #       Isliye sirf scale/crop variations use karte hain.
        enable_tta = getattr(cfg, 'ENABLE_TTA', False)
        if enable_tta:
            self.tta_transforms = [
                # View 1: Standard resize (same as base — included for averaging)
                self.transform,
                # View 2: Center crop (focuses on main content, ignores edges)
                transforms.Compose([
                    transforms.Resize((img_size + 28, img_size + 28)),
                    transforms.CenterCrop(img_size),
                    transforms.ToTensor(),
                    _norm,
                ]),
                # View 3: Larger center crop (more zoomed — catches fine details)
                transforms.Compose([
                    transforms.Resize((img_size + 56, img_size + 56)),
                    transforms.CenterCrop(img_size),
                    transforms.ToTensor(),
                    _norm,
                ]),
                # View 4: Brightness/contrast variation (different scan quality)
                transforms.Compose([
                    transforms.Resize((img_size, img_size)),
                    transforms.ColorJitter(brightness=0.15, contrast=0.15),
                    transforms.ToTensor(),
                    _norm,
                ]),
                # View 5: Padded resize (helps with edge-cropped documents)
                transforms.Compose([
                    transforms.Resize((img_size - 20, img_size - 20)),
                    transforms.Pad(10, fill=255),
                    transforms.ToTensor(),
                    _norm,
                ]),
            ]
            num_views = min(getattr(cfg, 'TTA_VIEWS', 5), len(self.tta_transforms))
            self.tta_transforms = self.tta_transforms[:num_views]
            print(f"[TTA] Selective mode: {len(self.tta_transforms)} views (runs only for Other/low-conf)")
        else:
            self.tta_transforms = []

    def _infer_single(self, img_tensor):
        """Run model on a single tensor, return softmax probabilities."""
        with torch.no_grad():
            logits = self.model(img_tensor)
            return torch.softmax(logits, dim=1)

    def predict_batch(self, images):
        if not images:
            return []
            
        threshold = getattr(cfg, 'CONFIDENCE_THRESHOLD', 60.0)
        other_override = getattr(cfg, 'OTHER_OVERRIDE_THRESHOLD', 20.0)
        
        try:
            tensors = [self.transform(img) for img in images]
            batch_tensor = torch.stack(tensors).to(self.device)
            
            with torch.no_grad():
                with self.model_lock:
                    logits = self.model(batch_tensor)
                    batch_single_probs = torch.softmax(logits, dim=1)
        except Exception:
            return [(None, 0.0)] * len(images)
            
        results = []
        for i, img in enumerate(images):
            try:
                single_probs = batch_single_probs[i].unsqueeze(0)
                single_1d = single_probs[0]
                s_top2_probs, s_top2_idx = torch.topk(single_1d, k=min(2, len(single_1d)))
                
                s_top1_conf = s_top2_probs[0].item() * 100.0
                s_top1_class = self.label_map.get(str(s_top2_idx[0].item()), "Unknown")
                
                if s_top1_class != "Other" and s_top1_conf >= threshold:
                    results.append((s_top1_class, round(s_top1_conf, 2)))
                    continue
                
                if self.tta_transforms:
                    with self.model_lock:
                        all_probs = [single_probs]
                        for tf in self.tta_transforms[1:]:
                            t = tf(img).unsqueeze(0).to(self.device)
                            all_probs.append(self._infer_single(t))
                        avg_probs = torch.stack(all_probs).mean(dim=0)
                    probs_1d = avg_probs[0]
                else:
                    probs_1d = single_1d
                    
                top2_probs, top2_indices = torch.topk(probs_1d, k=min(2, len(probs_1d)))
                top1_conf = top2_probs[0].item() * 100.0
                top1_idx = top2_indices[0].item()
                top1_class = self.label_map.get(str(top1_idx), "Unknown")
                
                top2_conf = top2_probs[1].item() * 100.0 if len(top2_probs) > 1 else 0.0
                top2_idx = top2_indices[1].item() if len(top2_indices) > 1 else -1
                top2_class = self.label_map.get(str(top2_idx), "Unknown") if top2_idx >= 0 else "Unknown"
                
                if top1_class != "Other" and top1_conf >= threshold:
                    results.append((top1_class, round(top1_conf, 2)))
                elif top1_class == "Other" and other_override > 0:
                    if top2_class not in ("Unknown", "Other") and top2_conf >= other_override:
                        results.append((top2_class, round(top2_conf, 2)))
                    else:
                        results.append(("Other", round(top1_conf, 2)))
                elif top1_conf < threshold:
                    results.append(("Other", round(top1_conf, 2)))
                else:
                    results.append((top1_class, round(top1_conf, 2)))
            except Exception:
                results.append((None, 0.0))
                
        return results

    def predict(self, image):
        try:
            if image is None: return None

            threshold = getattr(cfg, 'CONFIDENCE_THRESHOLD', 60.0)
            other_override = getattr(cfg, 'OTHER_OVERRIDE_THRESHOLD', 20.0)

            # ═══════════════════════════════════════════════════════════
            # STEP 1: Single-view prediction (fast, preserves accuracy)
            # ═══════════════════════════════════════════════════════════
            with self.model_lock:
                tensor = self.transform(image).unsqueeze(0).to(self.device)
                single_probs = self._infer_single(tensor)

            single_1d = single_probs[0]
            s_top2_probs, s_top2_idx = torch.topk(single_1d, k=min(2, len(single_1d)))

            s_top1_conf = s_top2_probs[0].item() * 100.0
            s_top1_class = self.label_map.get(str(s_top2_idx[0].item()), "Unknown")

            # If single view gives a REAL class (not Other) with confidence >= threshold
            # → trust it and return immediately (no TTA needed, avoids regressions)
            if s_top1_class != "Other" and s_top1_conf >= threshold:
                return (s_top1_class, round(s_top1_conf, 2))

            # ═══════════════════════════════════════════════════════════
            # STEP 2: Selective TTA — only runs when single view gave
            #         "Other" or low confidence (try to recover a real class)
            # ═══════════════════════════════════════════════════════════
            if self.tta_transforms:
                with self.model_lock:
                    all_probs = [single_probs]  # reuse the single-view result
                    for tf in self.tta_transforms[1:]:  # skip view 1 (already done)
                        t = tf(image).unsqueeze(0).to(self.device)
                        all_probs.append(self._infer_single(t))
                    avg_probs = torch.stack(all_probs).mean(dim=0)

                probs_1d = avg_probs[0]
            else:
                probs_1d = single_1d

            # Get top-2 from TTA-averaged (or single) probabilities
            top2_probs, top2_indices = torch.topk(probs_1d, k=min(2, len(probs_1d)))

            top1_conf = top2_probs[0].item() * 100.0
            top1_idx = top2_indices[0].item()
            top1_class = self.label_map.get(str(top1_idx), "Unknown")

            top2_conf = top2_probs[1].item() * 100.0 if len(top2_probs) > 1 else 0.0
            top2_idx = top2_indices[1].item() if len(top2_indices) > 1 else -1
            top2_class = self.label_map.get(str(top2_idx), "Unknown") if top2_idx >= 0 else "Unknown"

            # ═══════════════════════════════════════════════════════════
            # STEP 3: Smart decision on TTA result
            # ═══════════════════════════════════════════════════════════

            # 3a. If TTA recovered a real class → use it!
            if top1_class != "Other" and top1_conf >= threshold:
                return (top1_class, round(top1_conf, 2))

            # 3b. "Other" Override — if Other is top but 2nd-best is a real class
            if top1_class == "Other" and other_override > 0:
                if top2_class not in ("Unknown", "Other") and top2_conf >= other_override:
                    return (top2_class, round(top2_conf, 2))

            # 3c. Low confidence → Other
            if top1_conf < threshold:
                return ("Other", round(top1_conf, 2))

            return (top1_class, round(top1_conf, 2))
        except Exception:
            return (None, 0.0)

# ==================== THREAD WORKER ====================

def _process_single_voucher(voucher):
    file_url = voucher.get("file_url", "").strip()
    voucher_sno = voucher.get("sno")

    def _create_fail_tuple(reason="Not Available", status_code=None):
        return (
            voucher_sno,
            voucher.get("district"),
            voucher.get("block"),
            voucher.get("village"),
            voucher.get("village_code"),
            file_url if file_url else "No URL",
            reason,
            0.0,
            status_code  # Actual HTTP status code ya None
        )

    if not file_url:
        with _stats_lock:
            _stats["empty"] += 1
        _db_queue.put((True, voucher_sno, _create_fail_tuple("Not Available", None)))
        return voucher_sno

    image, status_code = download_image(file_url)
    if image is None:
        with _stats_lock:
            _stats["failed"] += 1
        _db_queue.put((True, voucher_sno, _create_fail_tuple("Not Available", status_code)))
        return voucher_sno

    prediction = batcher_instance.predict(image)

    # Memory optimization
    image.close()
    del image

    if prediction is None or prediction[0] is None:
        with _stats_lock:
            _stats["failed"] += 1
        _db_queue.put((True, voucher_sno, _create_fail_tuple("Not Available", status_code)))
        return voucher_sno

    class_name, confidence = prediction

    result_tuple = (
        voucher_sno,
        voucher.get("district"),
        voucher.get("block"),
        voucher.get("village"),
        voucher.get("village_code"),
        file_url,
        class_name,
        confidence,
        status_code  # Successful download ka HTTP code (usually 200)
    )

    _db_queue.put((True, voucher_sno, result_tuple))
    return voucher_sno

# ==================== MAIN LOGIC ====================

def extractData(cumulative_processed=0, grand_total=0):
    # Only fetch chunks if processing ALL, otherwise use IMAGES_TO_PROCESS
    fetch_limit = getattr(cfg, 'DB_FETCH_BATCH_SIZE', 2000) if IMAGES_TO_PROCESS is None else IMAGES_TO_PROCESS

    vouchers = fetch_voucher_images(limit=fetch_limit)
    total = len(vouchers)

    if total == 0:
        return False, cumulative_processed

    district_label = DISTRICT_FILTER if DISTRICT_FILTER else "ALL"
    month_label    = MONTH_FILTER    if MONTH_FILTER    else "ALL"
    print(f"\n[FILTER] District: '{district_label}' | Month: '{month_label}' -> {total} images fetched")

    with _stats_lock:
        _stats["db_saved"] = 0
        _stats["failed"] = 0
        _stats["empty"] = 0

    completed_count = 0
    executor = ThreadPoolExecutor(max_workers=MAX_WORKERS)

    futures = {executor.submit(_process_single_voucher, v): v for v in vouchers}

    for future in as_completed(futures):
        voucher = futures[future]
        completed_count += 1
        try:
            future.result()
        except Exception as e:
            print(f"\n[ERROR] Exception processing voucher {voucher['sno']}: {e}")
            with _stats_lock:
                _stats["failed"] += 1

        if completed_count % 10 == 0 or completed_count == total:
            with _stats_lock:
                failed = _stats["failed"]

            curr_overall = cumulative_processed + completed_count
            pct = (curr_overall / grand_total * 100) if grand_total > 0 else 0

            print(f"[PROGRESS] Overall: {curr_overall}/{grand_total} ({pct:.1f}%) | Batch: {completed_count}/{total} | Actual Failures: {failed}        ", end='\r')
            if completed_count == total:
                print()

    executor.shutdown(wait=True)

    # Force the DB writer to flush before printing stats
    _db_queue.put("FLUSH")
    _db_queue.join()

    cumulative_processed += total

    with _stats_lock:
        print(f"[DONE] Batch completed | Rows Written: {_stats['db_saved']} (includes 'Not Available') | Actual Failures: {_stats['failed']}")

    return True, cumulative_processed


def _get_combo_label(district, month):
    """District aur month ka ek readable label banao."""
    d = district if district else "ALL"
    m = month if month else "ALL"
    
    except_d = getattr(cfg, 'EXCEPT_DISTRICT', None)
    if not district and except_d:
        return f"District={d} (EXCEPT: {except_d}) | Month={m}"
    return f"District={d} | Month={m}"


def main():
    print("======================================================================")
    print("   IMAGE FETCH & CLASSIFICATION PIPELINE (MONTH-WISE VERSION)")
    print("======================================================================")
    
    except_dist = getattr(cfg, 'EXCEPT_DISTRICT', None)
    if except_dist:
        print(f"   [FILTER] Skipping Districts: {except_dist}")
        print("======================================================================")

    create_results_table()

    global classifier_instance, batcher_instance
    print("[INFO] Loading Model into memory...")
    classifier_instance = ImageClassifier(MODEL_PATH, LABEL_MAP_PATH, DEVICE)
    batch_size = getattr(cfg, 'BATCH_SIZE', 16)
    batch_timeout = getattr(cfg, 'BATCH_TIMEOUT', 0.1)
    batcher_instance = DynamicBatcher(classifier_instance, batch_size=batch_size, timeout=batch_timeout)
    print("[OK] Model Loaded and Batcher Initialized.")

    # --- Normalize DISTRICT config ---
    if isinstance(cfg.DISTRICT, list):
        districts_to_process = cfg.DISTRICT
    elif isinstance(cfg.DISTRICT, str):
        districts_to_process = [cfg.DISTRICT]
    else:
        districts_to_process = [None]  # None = all districts

    # --- Normalize MONTH config ---
    if isinstance(cfg.MONTH, list):
        months_to_process = cfg.MONTH
    elif isinstance(cfg.MONTH, str):
        months_to_process = [cfg.MONTH]
    else:
        months_to_process = [None]  # None = all months

    global DISTRICT_FILTER, MONTH_FILTER, WHERE_CLAUSE

    # Start the DB writer thread ONCE for the entire pipeline run
    db_thread = threading.Thread(target=_db_writer_worker, daemon=True)
    db_thread.start()

    # --- Outer loop: Months ---
    for current_month in months_to_process:
        # Calculate total for the entire month (considering EXCEPT_DISTRICT if any)
        DISTRICT_FILTER = None
        MONTH_FILTER = current_month
        WHERE_CLAUSE = build_where_clause()
        month_total_pending = get_total_pending()
        
        m_label = current_month if current_month else "ALL"
        print(f"\n" + "*"*70)
        print(f"   [MONTH TRACKING] Total pending images for Month='{m_label}': {month_total_pending}")
        print("*"*70)

        # --- Inner loop: Districts ---
        for current_district in districts_to_process:
            DISTRICT_FILTER = current_district
            MONTH_FILTER    = current_month
            WHERE_CLAUSE    = build_where_clause()

            combo_label = _get_combo_label(current_district, current_month)

            print(f"\n======================================================================")
            print(f"      STARTING PROCESSING FOR: {combo_label}")
            print(f"======================================================================")

            print("\n[INFO] Calculating total pending images...")
            grand_total_pending = get_total_pending()
            if IMAGES_TO_PROCESS is not None and IMAGES_TO_PROCESS < grand_total_pending:
                grand_total_pending = IMAGES_TO_PROCESS

            print(f"[INFO] Total images to process for {combo_label}: {grand_total_pending}")

            if grand_total_pending == 0:
                print(f"[OK] No images to process for {combo_label}. Skipping...")
                continue

            cumulative_processed = 0

            while True:
                has_more, cumulative_processed = extractData(cumulative_processed, grand_total_pending)

                if not has_more:
                    print(f"\n[OK] All {cumulative_processed} vouchers for {combo_label} processed!")
                    break

                if IMAGES_TO_PROCESS is not None:
                    # If user specified a limit like 100, we don't loop indefinitely
                    break

    print("\n======================================================================")
    print("            ALL COMBINATIONS PROCESSED SUCCESSFULLY")
    print("======================================================================")
    
    print("\nWaiting for database writer to finish saving last records...")
    _db_queue.put(None)
    db_thread.join()
    print("[OK] All data saved. Pipeline completely finished.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n[STOP] Script forcefully interrupted by user! Exiting immediately...")
        os._exit(1)

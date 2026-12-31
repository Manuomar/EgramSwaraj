# EgramSwaraj Scraping Portal

Yeh portal EgramSwaraj se **Zilla Panchayat (ZP)**, **Block Panchayat (BP)**, aur **Gram Panchayat (GP)** ka data scrape karke MySQL mein store karta hai, phir voucher bill images ko ML model se classify karta hai, Gemini se structured bill data extract karta hai, aur Excel/CSV mein export karta hai.

---

## 📁 Folder Structure

| Folder | Kaam | Config File | Main Runner |
| --- | --- | --- | --- |
| `1.DataSracp ZillaPanchayat (ZP)` | Zilla Panchayat scraping | `config.py` | `run_zilla_panchayat_pipeline.py` |
| `2.DataScrap BlockPanchayat (BP)` | Block Panchayat scraping | `config.py` | `run_block_panchayat_pipeline.py` |
| `3.DataScrap GramPanchayat (GP)` | Gram Panchayat scraping | `config.py` | `run_full_pipeline.py` |
| `4.fetch_img_and_process_with_Model` | Voucher images/PDF download & ML classification (`efficientnet_b2`) | `config_pipeline.py` | `run_pipeline.py` |
| `5.download csv and db` | MySQL tables ko Excel/CSV mein export karna | `config.py` | `run_export_pipeline.py` |
| `6.Bills_to_structure_extraction_gemini` | Classified `'Bill'` images se Gemini ke through structured fields & line items extract karna | `config.py` | `export_pending_to_csv.py`, `gemini_pdf_parallel.py`, `import_csv_to_db.py` |
| `Automation_EgramSwaraj` | Legacy/automation scripts | — | — |

---

## 🔄 Working Flow

```mermaid
flowchart TD
    A["EgramSwaraj Portal"] --> B1["1. Zilla Panchayat (ZP)"]
    A --> B2["2. Block Panchayat (BP)"]
    A --> B3["3. Gram Panchayat (GP)"]

    B1 --> DB[("MySQL Database\n(e.g. test_egram / egram_all_data_2026_27)")]
    B2 --> DB
    B3 --> DB

    DB --> M4["4. Image Fetch & ML Classification\n(migrate_database.py -> fetch_and_classify_images.py)"]
    M4 -->|"image_classification_results"| DB

    DB --> M5["5. Export Pipeline\n(Excel / CSV in data/)"]
    DB --> M6["6. Gemini Bill Extraction\n(structured_data_results & items)"]
    M6 --> DB
```

### Scraping Modules (1, 2, 3) ka internal flow

Har scraping pipeline **5 steps** mein chalti hai:

- **ZP (`run_zilla_panchayat_pipeline.py`):**
  1. `Approved_Action_Plan_Report` — Districts fetch karke `approved_action_plan_report` table mein save karta hai.
  2. `Voucher_Wise_Summary_Report_fast` — Pending districts ke vouchers & payment rows fetch karta hai.
  3. `M_ActionSoft_Photo_Uploaded_Report_fast` — Photo upload report fetch karta hai.
  4. `View_Activity_Details_Report_fast` — Voucher table se activity details fetch karta hai.
  5. `Expenditure_Details_Report_fast` — Expenditure details fetch karta hai aur date tracking update karta hai.

- **BP (`run_block_panchayat_pipeline.py`):**
  1. `Approved_Action_Plan_Report` — Blocks fetch karke save karta hai.
  2. `Voucher_Wise_Summary_Report_fast` — Pending blocks ke vouchers fetch karta hai.
  3. `M_ActionSoft_Photo_Uploaded_Report_fast` — *(filhaal runner mein commented out hai)*
  4. `View_Activity_Details_Report_fast` — Activity details fetch karta hai.
  5. `Expenditure_Details_Report_fast` — Expenditure details fetch karta hai.

- **GP (`run_full_pipeline.py`):**
  1. `run_step1_get_villages` — Districts/Blocks/Villages fetch karke save karta hai.
  2. `run_voucher_pipeline` — Pending villages ke vouchers fetch karta hai.
  3. `View_Activity_Details_Report_fast` — Activity details fetch karta hai.
  4. `Expenditure_Details_Report_fast` — Expenditure details fetch karta hai.
  5. `M_ActionSoft_Photo_Uploaded_Report_fast` — Photo upload report fetch karta hai.

### Module 4 (`run_pipeline.py`) ka flow
1. `migrate_database.py` — `SOURCE_TABLE` mein `image_classified` tracking column ensure karta hai (crash-safe & duplicate-proof).
2. `fetch_and_classify_images.py` — `file_url` se image/PDF download karke `Model_to_process_img/best_model.pth` se classify karta hai aur `image_classification_results` mein save karta hai.

### Module 5 (`run_export_pipeline.py`) ka flow
- `download_from_db.py` — `TARGET_TABLE` list ki tables ko MySQL se read karke `OUTPUT_DIR` (`data/`) mein Excel/CSV mein export karta hai.

### Module 6 (Gemini Extraction) ka flow
1. `export_pending_to_csv.py` — Pending `'Bill'` classified records ko CSV mein nikaalta hai.
2. `gemini_pdf_parallel.py` — Gemini API keys rotate karke bill fields aur items extract karta hai.
3. `import_csv_to_db.py` — Extracted CSVs ko `structured_data_results` aur `structured_data_items` tables mein import karta hai.

---

## ⚙️ Config Kaise Set / Add Karein

Har module ki apni alag config file hai. Pipeline run karne se pehle **jis module ko chalana hai, uski config file zaroor check aur update karein** (especially `DB_CONFIG['database']`).

### 1. Scraping Modules (`1`, `2`, `3`) — `config.py`

In teeno mein yeh common settings hoti hain:

```python
DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "",
    "database": "test_egram",   # Target MySQL database name
    "port": 3306,               # GP/ZP mein optional (default 3306)
}

STATE_CODE = "9"                # 9 = Uttar Pradesh
FINANCIAL_YEAR = "2026"         # FY 2026-27

# Sirf module-specific year key:
#   ZP -> DISTRICT_FETCH_YEAR = "2025"
#   BP -> BLOCK_FETCH_YEAR    = "2026"
#   GP -> VILLAGE_FETCH_YEAR  = "2025"

# District filter ke 3 options:
DISTRICT_FILTER = None                        # Poora state
# DISTRICT_FILTER = "Agra"                    # Sirf ek district
# DISTRICT_FILTER = ["Agra", "Lucknow"]       # Multiple districts

# Financial year months (April=4 ... March=3)
VOUCHER_MONTHS = [8]
# VOUCHER_MONTHS = [4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2, 3]

# Test Mode
TEST_MODE = True                # True = limited run, False = full run
TEST_BLOCK_LIMIT = 1            # ZP: first N districts | BP/GP: first N blocks

# Expenditure tracking
FORCE_EXPENDITURE_UPDATE = False

# Continuous auto-restart loop
AUTO_RESTART_LOOP = False
AUTO_RESET_APPROVED_ACTION = False
LOOP_DELAY_SECONDS = 10
MAX_LOOP_ITERATIONS = None
```

> **Performance / Rate-limit keys:** Har scraper ke apne tunable keys hain (`VOUCHER_*`, `ACTIVITY_*`, `EXPENDITURE_*`, `PHOTO_*`), jaise `*_MAX_WORKERS`, `*_REQUEST_TIMEOUT`, `*_MAX_RETRIES`, `*_RETRY_BACKOFF`, `*_REQUESTS_PER_SEC`, `*_BURST`, `*_INSERT_BATCH_SIZE`. GP mein extra `VOUCHER_DETAIL_WORKERS` bhi hai.

#### `TEST_MODE` kaise kaam karta hai?
- **ZP:** `TEST_MODE = True` par Step 1 (districts), Step 2 (vouchers), aur Step 3 (photos) sirf pehle `TEST_BLOCK_LIMIT` **district(s)** process karte hain.
- **BP:** `TEST_MODE = True` par Step 1 (blocks), Step 2 (vouchers), aur Step 3 (photos) sirf pehle `TEST_BLOCK_LIMIT` **block(s)** process karte hain.
- **GP:** `TEST_MODE = True` par Step 1 sirf pehle `TEST_BLOCK_LIMIT` **block(s)** ke villages lata hai, aur Voucher/Photo steps pending villages ko pehle `TEST_BLOCK_LIMIT` unique `block_code`(s) tak limit karte hain.
- Activity & Expenditure steps directly `voucher_wise_summary_report` table se pending rows uthate hain — fresh `test_egram` DB mein chalane par woh automatically sirf usi test block/district ke vouchers process karte hain.

---

### 2. Image Classification (`4.fetch_img_and_process_with_Model`) — `config_pipeline.py`

> **Important:** Is module mein file ka naam `config.py` **nahi**, **`config_pipeline.py`** hai. `migrate_database.py`, `fetch_and_classify_images.py`, aur `reset_not_available.py` sabhi directly `config_pipeline.py` ka `DB_CONFIG` use karte hain.

```python
DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "",
    "database": "test_egram",
    "port": 3306,
}
DATABASE = "test_egram"
SOURCE_TABLE = "voucher_wise_summary_report"
RESULTS_TABLE = "image_classification_results"

MODEL_PATH = "best_model.pth"           # Model_to_process_img/ ke andar check hota hai
LABEL_MAP_PATH = "label_map.json"
MODEL_NAME = "efficientnet_b2"
IMG_SIZE = 260
CONFIDENCE_THRESHOLD = 60

DISTRICT = None
EXCEPT_DISTRICT = None
MONTH = None
USE_THREADING = True
MAX_WORKERS = 40
SAVE_CSV = False
```

---

### 3. Export Module (`5.download csv and db`) — `config.py`

```python
DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "",
    "database": "egram_all_data_2026_27",
    "port": 3306,
}

EXPORT_FORMAT = "excel"     # "excel" ya "csv"
TARGET_TABLE = [
    "approved_action_plan_report",
    "voucher_wise_summary_report",
    "voucher_wise_summary_report_payment",
    "image_classification_results",
]
DISTRICT_FILTER = None
MONTH_FILTER = None
START_DATE = None
END_DATE = None
OUTPUT_DIR = "data"
EXCEL_MAX_ROWS_PER_SHEET = 1000000
FETCH_CHUNK_SIZE = 100000
```

---

### 4. Gemini Bill Extraction (`6.Bills_to_structure_extraction_gemini`) — `config.py`

```python
DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "",
    "database": "egram_all_data_2026_27",
    "port": 3306,
}

SOURCE_TABLE = "image_classification_results"
VOUCHER_TABLE = "voucher_wise_summary_report"
DESTINATION_TABLE = "structured_data_results"
ITEMS_DESTINATION_TABLE = "structured_data_items"

CLASSIFICATION_FILTER = ["Bill"]
DISTRICT = "prayagraj"
MONTH = None

FIELDS_TO_EXTRACT = [
    "vendor_name", "payee_name", "invoice_number", "invoice_date", "gstin",
    "phone_number", "bank_name", "bank_account_number", "ifsc_code",
    "subtotal", "cgst", "sgst", "igst", "gst_amount", "tds", "grand_total", "items",
]

# Apni real Gemini API keys daalein (public git repo mein commit na karein)
GEMINI_API_KEYS = ["YOUR_GEMINI_API_KEY_1", "YOUR_GEMINI_API_KEY_2"]
```

---

### Naya Config Option Kaise Add Karein?

1. Relevant module ki config file (`config.py`, ya Module 4 mein `config_pipeline.py`) mein apna key add karein:
   ```python
   MY_NEW_OPTION = True
   ```
2. Us module ki script mein `import config` (ya `import config_pipeline as cfg`) ke baad safe default ke saath read karein:
   ```python
   my_option = getattr(config, "MY_NEW_OPTION", False)
   ```
3. Agar pipeline ke multiple steps usse use karte hain, toh har step ke `extractData(...)` / runner mein pass ya read karein (aur optional override ke liye default `None` parameter rakhein).

---

## ▶️ Pipelines Kaise Run Karein

Har module apne folder ke andar se run karein:

```powershell
# 1. Zilla Panchayat
cd "1.DataSracp ZillaPanchayat (ZP)"
python run_zilla_panchayat_pipeline.py

# 2. Block Panchayat
cd "2.DataScrap BlockPanchayat (BP)"
python run_block_panchayat_pipeline.py

# 3. Gram Panchayat
cd "3.DataScrap GramPanchayat (GP)"
python run_full_pipeline.py

# 4. Image Fetch & ML Classification
cd "4.fetch_img_and_process_with_Model"
python run_pipeline.py

# 5. Export DB to Excel/CSV
cd "5.download csv and db"
python run_export_pipeline.py
```

### Useful CLI Flags (Modules 1, 2, 3)

```powershell
python run_block_panchayat_pipeline.py --loop            # Continuous auto-restart loop
python run_block_panchayat_pipeline.py --no-loop         # Single run (config override)
python run_block_panchayat_pipeline.py --loop-delay 30   # Cycles ke beech 30s wait
python run_block_panchayat_pipeline.py --reset-approved  # Flags reset karke exit
```

---

## 🛠️ Important Notes

- **Database sync:** Scraping, Module 4, Module 5, aur Module 6 sabhi ka `DB_CONFIG['database']` same hona chahiye jab ek hi pipeline flow mein chala rahe hon (e.g. test ke liye `test_egram`, full run ke liye `egram_all_data_2026_27`).
- **Model files (Module 4):** `best_model.pth` aur `label_map.json` `4.fetch_img_and_process_with_Model/Model_to_process_img/` ke andar rakhe hain.
- **API keys security:** `6.Bills_to_structure_extraction_gemini/config.py` mein real API keys hain — repo share ya commit karne se pehle unhe rotate/remove ya environment variables mein move karein.

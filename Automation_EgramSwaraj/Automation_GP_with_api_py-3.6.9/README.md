# 🏛️ eGramSwaraj Master Automation Pipeline & Sync System

Ek single centralized pipeline jo eGramSwaraj portal se **Gram Panchayat data scrape**, **voucher invoice images classify (AI model)**, **unified report (`report_invoice_classification`) generate**, aur **Download vs API Live timestamps track** karti hai.

---

## 📑 Table of Contents
1. [🏗️ Architecture & Pipeline Flow](#️-architecture--pipeline-flow)
2. [🗄️ Database Tables & Roles](#️-database-tables--roles)
3. [⚙️ Configuration Guide (`master_config.py`)](#️-configuration-guide-master_configpy)
4. [🚀 Daily Usage & CLI Commands](#-daily-usage--cli-commands)
5. [📊 Sync & API Live Tracking System](#-sync--api-live-tracking-system)
6. [💡 Common Scenarios & Recipes](#-common-scenarios--recipes)

---

## 🏗️ Architecture & Pipeline Flow

Jab aap `python run_master.py` chalate hain, toh yeh 5 steps sequentially execute hote hain:

```mermaid
flowchart TD
    subgraph S1["1. Raw Scraping Phase"]
        V1["approved_action_plan_report<br/>(District, Block, Village, Code)"]
        V2["voucher_wise_summary_report<br/>(Voucher No, Date, Scheme, Activity)"]
        V3["voucher_wise_summary_report_payment<br/>(Vendor Name, Amount, Mode)"]
        V4["view_activity_details_* & photos<br/>(Activity, Expenditure, Photos)"]
        V1 --> V2
        V2 --> V3
        V2 --> V4
    end

    subgraph S2["2. AI Image Classification Phase"]
        V2 --"file_url"--> C1["EfficientNet-B2 Model<br/>(Image Classification)"]
        C1 --> C2["image_classification_results<br/>(voucher_sno, classification, confidence)"]
    end

    subgraph S3["3. Unified Report & Sync Engine (report_sync_manager.py)"]
        V2 & V3 & C2 --> M1["JOIN on sno / vwsr_sno / voucher_sno"]
        M1 --> T1["report_invoice_classification<br/>(Unified Final Master Table)"]
        M1 --> T2["data_sync_tracker<br/>(Batch Download & API Live Dates)"]
        M1 --> T3["report_item_sync_tracker<br/>(Row-level Download & API Status)"]
    end

    subgraph S4["4. API Live & Status Phase"]
        T1 & T2 & T3 --> P1["Status: DOWNLOADED -> CLASSIFIED -> LIVE in API"]
    end

    subgraph S5["5. Export Phase"]
        T1 & T2 & T3 --> E1["data/All_Tables_Export_*.xlsx<br/>(Multi-Sheet Excel Workbook)"]
    end
```

---

## 🗺️ Visual Column Mapping & Data Lineage (Kahan Se Kya Aata Hai)

Yeh chart dikhata hai ki `report_invoice_classification` ka har column kis source table se merge hokar aata hai:

```
[voucher_wise_summary_report]
  ├── financial_year ───────────────► report_invoice_classification.financial_year
  ├── district ─────────────────────► report_invoice_classification.district
  ├── block ────────────────────────► report_invoice_classification.block
  ├── village ──────────────────────► report_invoice_classification.village
  ├── village_code ─────────────────► report_invoice_classification.village_code
  ├── voucher_no ───────────────────► report_invoice_classification.voucher_number
  ├── voucher_date ─────────────────► report_invoice_classification.voucher_date
  ├── scheme_name ──────────────────► report_invoice_classification.scheme_name
  ├── activity_code ────────────────► report_invoice_classification.activity_code
  ├── activity_name ────────────────► report_invoice_classification.activity_name
  ├── file_url ─────────────────────► report_invoice_classification.file_url
  └── voucher_details_url ──────────► report_invoice_classification.voucher_details_url

[voucher_wise_summary_report_payment] (JOIN on vwsr_sno = vwsr.sno)
  ├── name ─────────────────────────► report_invoice_classification.vendor_name
  └── amount ───────────────────────► report_invoice_classification.vendor_amount (as INT)

[image_classification_results] (JOIN on voucher_sno = vwsr.sno)
  ├── classification ───────────────► report_invoice_classification.classification
  └── confidence ───────────────────► report_invoice_classification.confidence

[System / Sync Manager]
  ├── status (Managed) ─────────────► 'DOWNLOADED' -> 'CLASSIFIED' -> 'LIVE'
  ├── created_at ───────────────────► NOW()
  └── updated_at ───────────────────► NOW() (on API Live or update)

[Portal pe unavailable (NULL)]:
  division, image_group, vendor_account_no, matched, master_master_sno, master_master_count
```

### Flow Details:
1. **Scraper (`egram_scraper/`)**:
   - Har village ke vouchers, payments, activities aur photo uploads download karta hai.
   - Har section ka exact fetch timestamp save hota hai: `voucher_fetched_date`, `photo_fetched_date`, `expenditure_fetched_date`.
2. **Image Classifier (`image_classifier/`)**:
   - Vouchers ki images ko download karke AI model se predict karta hai (`Bill`, `Muster Roll`, `Blank`, `Others`) aur confidence score nikalta hai.
   - Jo image pehle classify ho chuki hai, wo skip ho jaati hai (`image_classified = 1`).
3. **Report & Sync Engine (`report_sync_manager.py`)**:
   - Vouchers, payment vendor details, aur image predictions ko merge karke **`report_invoice_classification`** table me populate karta hai.
   - `UNIQUE KEY (voucher_details_url, vendor_name, vendor_amount)` ki wajah se 0 duplicate rows banti hain.
   - Download date (`download_completed_at`) aur voucher date range (`voucher_date_from` to `voucher_date_to`) record hoti hai.
4. **Export (`data_export/`)**:
   - Month end (e.g. 28th ya 31st) par ya manual command dene par poore database ko ek clean Excel workbook me export karta hai.

---

## 🗄️ Database Tables & Complete Schema Reference

### 1. Source Scraper Tables (Raw Tables)

#### A. `approved_action_plan_report` (Village Directory)
| Column Name | Type | Key | Description |
| :--- | :--- | :--- | :--- |
| `sno` | `INT` | PK | Serial Number |
| `state_code` | `VARCHAR(10)` | | State Code (e.g. `'9'` for UP) |
| `financial_year` | `VARCHAR(20)` | | Plan Year (e.g. `'2025-2026'`) |
| `district` | `VARCHAR(100)` | | District Name (e.g. `'Agra'`) |
| `block` | `VARCHAR(100)` | | Block Name (e.g. `'Bah'`) |
| `village_panchayat` | `VARCHAR(150)` | | Gram Panchayat Name |
| `village_code` | `VARCHAR(30)` | | Local Body Code |
| `get_voucher_details`| `INT` | | `0` = Pending, `1` = Vouchers Fetched |
| `voucher_fetched_date`| `DATETIME` | | Timestamp of voucher fetch |
| `get_photo_uploaded` | `INT` | | `0` = Pending, `1` = Photos Fetched, `2` = Empty |
| `photo_fetched_date` | `DATETIME` | | Timestamp of photo fetch |

#### B. `voucher_wise_summary_report` (Voucher Main Table)
| Column Name | Type | Key | Description |
| :--- | :--- | :--- | :--- |
| `sno` | `INT` | PK | Unique ID |
| `financial_year` | `VARCHAR(20)` | | e.g. `'2026-2027'` |
| `district` | `VARCHAR(100)` | | District |
| `block` | `VARCHAR(100)` | | Block |
| `village` | `VARCHAR(150)` | | Village |
| `village_code` | `VARCHAR(30)` | | Village Code |
| `voucher_no` | `VARCHAR(100)` | | Voucher Number |
| `voucher_date` | `DATE` | | Voucher Date |
| `scheme_name` | `VARCHAR(255)` | | Scheme Name |
| `activity_code` | `VARCHAR(50)` | | Activity Code |
| `activity_name` | `TEXT` | | Activity Description |
| `file_url` | `VARCHAR(500)` | | Voucher Invoice Image Link |
| `voucher_details_url` | `VARCHAR(500)` | UNIQUE | Full webpage link (`INSERT IGNORE` uses this) |
| `image_classified` | `INT` | | `0` = Pending, `1` = Classified by AI |
| `expenditure_details_fetched` | `INT` | | `0` = Pending, `1` = Done, `2` = Empty |
| `expenditure_fetched_date` | `DATETIME` | | Timestamp of expenditure fetch |

#### C. `voucher_wise_summary_report_payment` (Vendor Payment Table)
| Column Name | Type | Key | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INT` | PK | Auto-increment ID |
| `vwsr_sno` | `INT` | FK | References `voucher_wise_summary_report.sno` |
| `nature_of_payment` | `VARCHAR(100)` | | e.g. `'Direct Payment'` |
| `mode` | `VARCHAR(50)` | | e.g. `'PFMS'`, `'Cheque'` |
| `name` | `VARCHAR(150)` | | Vendor / Agency Name |
| `amount` | `DECIMAL(15,2)` | | Amount in ₹ |

---

### 2. AI Classification Table: `image_classification_results`
| Column Name | Type | Key | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INT` | PK | Auto-increment ID |
| `voucher_sno` | `INT` | UNIQUE | References `voucher_wise_summary_report.sno` |
| `file_url` | `VARCHAR(500)` | | Image URL |
| `classification` | `VARCHAR(100)` | | Prediction (`'Bill'`, `'Mast roll'`, `'Blank'`, `'Others'`) |
| `confidence` | `DECIMAL(5,2)` | | Confidence % (e.g. `81.34`) |
| `created_at` | `DATETIME` | | Timestamp of classification |

---

### 3. Unified Client Table: `report_invoice_classification`
Client ke target schema ke mutabiq combined final report:

| Column Name | Type | Status | Source / Calculation |
| :--- | :--- | :--- | :--- |
| `id` | `BIGINT UNSIGNED AUTO_INCREMENT` | ✅ Auto | Primary Key |
| `financial_year` | `VARCHAR(9)` | ✅ Available | `voucher_wise_summary_report.financial_year` |
| `district` | `VARCHAR(50)` | ✅ Available | `voucher_wise_summary_report.district` |
| `block` | `VARCHAR(100)` | ✅ Available | `voucher_wise_summary_report.block` |
| `village` | `VARCHAR(100)` | ✅ Available | `voucher_wise_summary_report.village` |
| `village_code` | `VARCHAR(20)` | ✅ Available | `voucher_wise_summary_report.village_code` |
| `voucher_number` | `VARCHAR(60)` | ✅ Available | `voucher_wise_summary_report.voucher_no` |
| `voucher_date` | `DATE` | ✅ Available | `voucher_wise_summary_report.voucher_date` |
| `vendor_amount` | `INT(11)` | ✅ Available | `CAST(voucher_wise_summary_report_payment.amount AS UNSIGNED)` |
| `vendor_name` | `VARCHAR(100)` | ✅ Available | `voucher_wise_summary_report_payment.name` |
| `scheme_name` | `VARCHAR(150)` | ✅ Available | `voucher_wise_summary_report.scheme_name` |
| `activity_code` | `VARCHAR(50)` | ✅ Available | `voucher_wise_summary_report.activity_code` |
| `activity_name` | `VARCHAR(255)` | ✅ Available | `voucher_wise_summary_report.activity_name` |
| `classification` | `VARCHAR(100)` | ✅ Available | `image_classification_results.classification` |
| `confidence` | `DECIMAL(5,2)` | ✅ Available | `image_classification_results.confidence` |
| `file_url` | `VARCHAR(255)` | ✅ Available | `voucher_wise_summary_report.file_url` |
| `voucher_details_url` | `VARCHAR(255)` | ✅ Available | `voucher_wise_summary_report.voucher_details_url` |
| `division` | `VARCHAR(50)` | ⚪ NULL | eGramSwaraj portal pe available nahi hai |
| `image_group` | `VARCHAR(100)` | ⚪ NULL | Verification ke baad fill hota hai |
| `vendor_account_no` | `VARCHAR(100)` | ⚪ NULL | Security reasons se portal pe masked hai |
| `status` | `VARCHAR(20)` | 🟡 Managed | `'DOWNLOADED'` ➔ `'CLASSIFIED'` ➔ `'LIVE'` |
| `matched` | `TINYINT(4)` | ⚪ NULL | Internal client reconciliation flag |
| `master_master_sno` | `MEDIUMTEXT` | ⚪ NULL | Client internal master ID |
| `master_master_count`| `INT(11)` | ⚪ NULL | Client internal master count |
| `created_at` | `DATETIME` | ✅ Available | Record insert timestamp (`NOW()`) |
| `updated_at` | `DATETIME` | ✅ Available | Record update timestamp (`NOW()`) |

> **Deduplication Constraint**: `UNIQUE KEY uq_voucher_vendor (voucher_details_url(150), vendor_name(50), vendor_amount)`
> Ensures multiple runs never create duplicate rows for the same payment vendor.

---

### 4. Download Tracking Table: `data_sync_tracker`

Yeh table har scraping run ka complete download metadata store karti hai:

```sql
CREATE TABLE data_sync_tracker (
    id                     BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    batch_id               VARCHAR(100) UNIQUE,
    financial_year         VARCHAR(9),
    voucher_date_from      DATE,           -- Sabse purana voucher date
    voucher_date_to        DATE,           -- Sabse naya voucher date (kis date tk download kiya)
    download_completed_at  DATETIME,       -- Kab download complete hua
    total_downloaded       INT DEFAULT 0,  -- Total vouchers fetched
    total_classified       INT DEFAULT 0,  -- Total classified count
    created_at             DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at             DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);
```

---

## 🔄 Record Ka Lifecycle (Kaise Move Hota Hai)

1. **Scraped**:
   - Scraper ne eGram portal se voucher fetch kiya aur `voucher_wise_summary_report` me insert kiya. `voucher_fetched_date` record ho gayi.
2. **Classified**:
   - AI model ne invoice image ko scan karke `Bill` / `Mast roll` classify kiya aur `image_classification_results` me daala.
3. **Report Merged & Download Tracked**:
   - `report_sync_manager.py` ne tables ko merge karke `report_invoice_classification` me populate kiya (`status` is kept `NULL`).
   - `data_sync_tracker` me Download Timestamp (`download_completed_at`), Voucher Date Range (`voucher_date_from` -> `voucher_date_to`), aur Total Download Count note ho gaya.
4. **Month-End Export**:
   - Month end par `python run_master.py --export` run karne par `data/` folder me complete Excel workbook export ho gayi jisme Sheet #1 par `report_invoice_classification` aur Sheet #2 par `data_sync_tracker` available hai.

---

## ⚙️ Configuration Guide (`master_config.py`)

Sabhi settings sirf ek file [`master_config.py`](file:///c:/Users/manuo/OneDrive/Desktop/EgramSwaraj%20Project/Automation_EgramSwaraj/master_config.py) me manage hoti hain:

```python
# 1. Database Connection
DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "",
    "database": "egram_automation_test_live",  # Aapka target database
    "port": 3306,
}

# 2. Master Pipeline Switches
RUN_SCRAPER           = True    # Step 1: Scrape website
RUN_IMAGE_CLASSIFIER  = True    # Step 2: Classify voucher images
RUN_REPORT_GENERATION = True    # Step 3: Build report_invoice_classification & sync tracker
RUN_EXPORT            = True    # Step 4: Export to Excel
RUN_FORMAT            = False   # Step 5: Format Excel report

# 3. Roz ke run ke liye Active Month:
VOUCHER_MONTHS = [8]            # e.g. August = 8, September = 9

# 4. Daily Update Mode Settings:
SKIP_STEP1_IF_VILLAGES_EXIST = True  # Village list already DB me hai toh Step 1 skip hoga
FRESH_SCRAPE_START           = True  # Har village me naye vouchers check karega (INSERT IGNORE se purana data safe rahega)
VOUCHER_DATE_FILTER          = None  # Specific date nikalni ho toh "31/08/2026", warna None

# 5. Expenditure Tracking (Zero dynamic columns):
FORCE_EXPENDITURE_UPDATE = False     # True karne par hi already fetched expenditure ko re-scrape karega

# 6. Auto-Export on Month End:
AUTO_EXPORT_ENABLED = True
AUTO_EXPORT_DAY     = 28             # Har mahine ki 28+ date ko auto-export karega
```

---

## 🚀 Daily Usage & CLI Commands

Terminal open karein `Automation_EgramSwaraj` folder me:

### 1. Roz Ka Daily Automated Run:
```bash
python run_master.py
```
> **Kya karega**: Step 1 (Scraper) ➔ Step 2 (Classifier) ➔ Step 3 (Report & Sync Tracker) ➔ Step 4 (Export agar month-end hai).

### 2. Download vs API Live Status Check:
```bash
python run_master.py --sync-status
```
> **Kya dikhayega**:
> - Total Report Rows
> - Total Vouchers Downloaded & Timestamps
> - Voucher Date Range (`2026-08-01 -> 2026-08-29`)
> - Live in API count vs Pending API Push count
> - Recent sync batches history

### 3. Overall Database Progress Report:
```bash
python run_master.py --status
```
> **Kya dikhayega**: District-wise village scraping progress, last 7 days velocity, aur image classification breakdown.

### 4. Sirf Report Table Build / Refresh Karna:
```bash
python run_master.py --report-only
```

### 5. Data Ko API Me LIVE Mark Karna:
```bash
python run_master.py --mark-api-live
```
> **Kya karega**: Pending downloaded records ko API live mark kar dega, `api_live_at = NOW()`, `status = 'LIVE'` set karega.

### 6. On-Demand Excel Export:
```bash
python run_master.py --export
```
> **Output**: `data/All_Tables_Export_All_Districts_<timestamp>.xlsx` file banegi jisme `report_invoice_classification` aur tracking sheets included rahengi.

---

## 💡 Common Scenarios & Recipes

### Scenario A: "Main roz run karunga, time kaise bachega aur naya data kaise aayega?"
- **Config**: `VOUCHER_MONTHS = [8]` (sirf current active month), `SKIP_STEP1_IF_VILLAGES_EXIST = True`, `FRESH_SCRAPE_START = True`.
- **Kaam kaise karega**:
  1. Step 1 skip hoga (time bacha).
  2. Sirf current month (August) ke villages scan honge (time bacha).
  3. Agar kisi village me naya voucher aaya hai toh wo insert ho jayega.
  4. Jo vouchers pehle se download the unhe MySQL ka `INSERT IGNORE` skip kar dega (zero duplication).
  5. Classifier sirf naye vouchers ki images process karega.
  6. `report_invoice_classification` me naye records add ho jayenge.

### Scenario B: "Month End (31 August) ko mujhe data chahiye"
- Aap `python run_master.py --export` run karenge.
- `data/` folder me complete formatted Excel workbook ready milegi.

### Scenario C: "Future me jab API milegi tab kya hoga?"
- Jab data API me send karenge, script API response receive karegi aur `report_sync_manager.mark_as_api_live()` call karegi.
- Tracking table me note ho jayega:
  - Kis date & time ko data API me gaya (`api_live_at = NOW()`)
  - Kitne records gaye (`total_pushed = 3,218`)
  - Kis voucher date range ka data gaya (`2026-08-01 to 2026-08-29`)
  - Status automatically `'LIVE'` mark ho jayega.

### 7. Voucher Matching & Enrichment API:
```bash
python api_server.py
# ya
python run_master.py --api
```
> **Swagger Interactive Docs**: [http://localhost:8000/docs](http://localhost:8000/docs)
> **Endpoint**: `POST http://localhost:8000/api/match-vouchers`
> **Search Keys**: `village_code`, `voucher_date`, `voucher_number`, `vendor_amount`, `voucher_id`
> **Output**: `{ "matched": [...], "unmatched": [...] }` (enriched with `classification`, `confidence`, `file_url`, `voucher_details_url`, `activity_name`, `activity_description`, `activity_type`, `activity_status`, `asset_type`, `asset_category`, `asset_sub_category`, `focus_area`, `work_type`, `asset_unit_type`, `no_of_asset`, `physical_location_of_asset`, `is_handpump_maintenance`, `is_lighting_asset`).


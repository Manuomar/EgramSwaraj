# eGramSwaraj Data Scraper — Gram Panchayat (Village) Module

**Step 1 (Villages & Action Plan)**, **Step 2 (Photo Uploaded Report)**, **Step 3 (Voucher-Wise Summary)**, **Step 4 (Activity Details)**, aur **Step 5 (Expenditure Details)** ko fetch karta hai.

---

## Folder Structure

```text
DataScrap EgramSwaraj/
│
├── config.py                                  ← MASTER CONFIG: DB, district filter, months, workers
├── run_full_pipeline.py                       ← MAIN SCRIPT: Saare steps sequentially chalata hai
│
├── run_step1_get_villages.py                  ← STEP 1: Village list & Approved Action Plan fetcher
├── run_voucher_pipeline.py                    ← STEP 3: Voucher pipeline runner (wrapper)
├── M_ActionSoft_Photo_Uploaded_Report_fast.py ← STEP 2: Photo Uploaded Report fetcher
├── Voucher_Wise_Summary_Report_fast.py        ← STEP 3: Voucher scraping logic (main)
├── View_Activity_Details_Report_fast.py       ← STEP 4: Activity Details scraping logic
├── Expenditure_Details_Report_fast.py         ← STEP 5: Expenditure Details scraping logic
├── rate_limiter.py                            ← Shared token-bucket rate limiter
│
└── mysql_connector/
    ├── __init__.py
    ├── Approved_Action_Plan_Report_DB.py      ← Step 1 DB: CREATE + INSERT + status update
    ├── Voucher_Wise_Summary_Report_DB.py      ← Step 3 DB: CREATE + INSERT + resume tracking
    ├── View_Activity_Details_Report_DB.py     ← Step 4 DB: 5 tables + INSERT (activity, fund, approvals, progress)
    └── Expenditure_Details_Report_DB.py       ← Step 5 DB: expenditure table + INSERT
```

---

## Setup & Configuration (`config.py`)

**Sirf `config.py` open karo** — koi bhi individual script kholne ki zaroorat nahi.

### Core Settings

| Setting | Description |
|---------|-------------|
| `DB_CONFIG` | MySQL host, user, password, database name |
| `STATE_CODE` | State code (9 = UP) |
| `FINANCIAL_YEAR` | e.g. `"2026"` for FY 2026-27 |
| `VOUCHER_MONTHS` | e.g. `[4, 5, 6, 7]` (April to July), full year: `[4,5,6,7,8,9,10,11,12,1,2,3]` |
| `TEST_MODE` | `True` for 1-block test run |

### DISTRICT_FILTER — Teen Options

```python
# Poora state (UP)
DISTRICT_FILTER = None

# Sirf ek district
DISTRICT_FILTER = "Agra"

# Multiple districts — list format
DISTRICT_FILTER = ["Agra", "Lucknow", "Kanpur", "Unnao"]
```

**Note:** Exact/Word-prefix matching use hoti hai — `"Kanpur"` likhne par **`Kanpur Nagar`** aur **`Kanpur Dehat`** dono automatically fetch honge, jabki **`Prayagraj`** jaisa false match reject hoga.

### Per-Script TUNABLE SETTINGS

Har script ke workers, timeout, rate-limit `config.py` se tune karein:

| Setting Prefix | Applicable Script | Description |
|----------------|-------------------|-------------|
| `VOUCHER_*` | `Voucher_Wise_Summary_Report_fast.py` (Step 3) | Threads (`75`), Timeout (`20s`), Rate Limit (`35 req/s`), Batch (`500`) |
| `ACTIVITY_*` | `View_Activity_Details_Report_fast.py` (Step 4) | Threads (`20`), Timeout (`55s`), Rate Limit (`10 req/s`), Batch (`200`) |
| `EXPENDITURE_*` | `Expenditure_Details_Report_fast.py` (Step 5) | Threads (`10`), Timeout (`60s`), Rate Limit (`4 req/s`) |
| `PHOTO_*` | `M_ActionSoft_Photo_Uploaded_Report_fast.py` (Step 2) | Threads (`25`), Timeout (`25s`), Rate Limit (`8 req/s`), Batch (`300`) |

---

## Kaise Chalao (How to Run)

`config.py` set karne ke baad, poori pipeline ek command se chala do:

```bash
cd "DataScrap EgramSwaraj"
python run_full_pipeline.py
```

### Pipeline Steps (Sequentially Executed)

| Step | Script | Description |
|------|--------|-------------|
| 1 | `run_step1_get_villages.py` | Villages list fetch karta hai → `approved_action_plan_report` table |
| 2 | `M_ActionSoft_Photo_Uploaded_Report_fast.py` | Photo upload data fetch karta hai → `m_actionsoft_photo_uploaded_report` |
| 3 | `run_voucher_pipeline.py` | Voucher-wise payment data → `voucher_wise_summary_report` |
| 4 | `View_Activity_Details_Report_fast.py` | Activity details (5 tables) → DB |
| 5 | `Expenditure_Details_Report_fast.py` | Expenditure records → `view_activity_details_expenditure_details` |

---

## Zero Data Loss & Crash-Safe Architecture

Script ko kabhi bhi **`Ctrl+C`** se rokne par ya system crash hone par **0% Data Loss** aur **0 Duplicate Records** ki guarantee hai:

1. **Commit Priority Order:** Sabhi scripts mein pehle Actual Voucher/Activity Rows MySQL DB disk par Save (`conn.commit()`) hoti hain, aur Uske Baad hi Status Column (`get_voucher_details=1`, `activity_details_fetched`, `expenditure_details_fetched`) update hota hai.
2. **Automatic Crash-Safe Resume:** Re-run karne par DB se pending items hi uthaye jaate hain. Pehle se complete/empty items dubara fetch nahi honge.
   * **Fetch Status Codes (Step 4 & 5):**
     * `0` = Pending (Not fetched yet)
     * `1` = Fetched and has data (Successful details found)
     * `2` = Fetched but empty (No data found on server)
3. **Duplicate Protection:** Sabhi 9 MySQL tables par `UNIQUE KEY` + `INSERT IGNORE` laga hai, isliye duplicate records kabhi nahi banenge.
4. **Clean Ctrl+C Shutdown:** `Ctrl+C` dabane par bina kisi traceback error ke clean 1-line exit hota hai.

---

## Duplicate Protection Summary Table

| Table | UNIQUE Key | Guard |
|-------|-----------|-------|
| `approved_action_plan_report` | `(village_code, plan_code)` | INSERT IGNORE |
| `voucher_wise_summary_report` | `voucher_details_url` | INSERT IGNORE |
| `voucher_wise_summary_report_payment` | — | `if vwsr_sno:` guard |
| `view_activity_details_activity_details` | `(activity_code, plan_code)` | INSERT IGNORE |
| `view_activity_details_fund_allocation` | `(activity_code, plan_code, scheme, component)` | INSERT IGNORE |
| `view_activity_details_technical_approval_details` | `(activity_code, order_number)` | INSERT IGNORE |
| `view_activity_details_administrative_approval_details` | `(activity_code, order_no)` | INSERT IGNORE |
| `view_activity_details_physical_progress_details` | `(activity_code, asset_id, work_stage, date)` | INSERT IGNORE |
| `view_activity_details_expenditure_details` | `(activity_code, voucher_no, amount)` | INSERT IGNORE |

---

## Pipeline Reset Script (`reset_pipeline.py`)

Agar aapko pipeline ko dobara run karna hai (jaise ki naye bills/photos check karne ke liye), toh pehle status flags ko reset karna hoga:

```bash
python reset_pipeline.py
```
*Yeh script `approved_action_plan_report` table me status flags (`get_voucher_details` aur `get_photo_uploaded`) ko `0` par reset kar deti hai taaki pipeline poori tarah se dobara run ho sake (keeping existing records completely safe).*

---

## Expenditure Status Monthly Update Mode (`UPDATE_MODE`)

Expenditure statuses regularly update on the government website. To fetch updates from the server for a specific month (e.g., `"August"`) and track progress dynamically:

1. Open [config.py](file:///c:/Users/manuo/OneDrive/Desktop/EgramSwaraj%20Project/DataScrap%20EgramSwaraj/config.py) and set:
   ```python
   UPDATE_MODE = True
   UPDATE_MONTH = "August"
   ```
2. Run the expenditure scraper:
   ```bash
   python Expenditure_Details_Report_fast.py
   ```

### How it works:
1. **Dynamic Tracking Column**: The database dynamically adds a new column `expenditure_updated_{UPDATE_MONTH}` (e.g., `expenditure_updated_August`) to the `voucher_wise_summary_report` table if it doesn't exist.
2. **Re-scraping**: The scraper queries vouchers where `expenditure_updated_{UPDATE_MONTH} = 0`, thus re-crawling the data from the website for this update month.
3. **Database UPSERT Logic**: Using `ON DUPLICATE KEY UPDATE` in the database connector:
   - If a record is **new**, it is inserted into `view_activity_details_expenditure_details`.
   - If a record's status **has changed**, it is updated.
   - If the record is **identical**, it is skipped to save performance.
4. **State Progress**: Upon successful crawl, the dynamic column `expenditure_updated_{UPDATE_MONTH}` is marked as `1` (or `2` if empty/failed), making the pipeline resilient to connection loss or manual interruptions.



---

## Pipeline Exit & Activity Query Details

### ⚡ Instant Terminal Exit (Ctrl+C)
Pipeline scripts me `os._exit(0)` implementation active hai. Jab aap terminal par **Ctrl+C** dabate hain, toh process background threads ya socket timeouts ka wait kiye bina **INSTANTLY (0.01 seconds me)** stop ho jata hai.

### 📌 Default Activity Query (`SELECT DISTINCT`)
`mysql_connector/Voucher_Wise_Summary_Report_DB.py` me `getActivityCodes()` aur `getExpenditurePendingActivities()` functions by default standard `SELECT DISTINCT` query use karte hain:
```python
SELECT DISTINCT activity_code, financial_year, village_code 
FROM voucher_wise_summary_report 
WHERE activity_details_fetched = 0 
  AND activity_code IS NOT NULL AND activity_code != ''
```




# eGramSwaraj Data Scraper — Zilla Panchayat Module

**Step 1 (Districts & Action Plan)**, **Step 2 (Voucher-Wise Summary)**, **Step 3 (Photo Uploaded Report)**, **Step 4 (Activity Details)**, aur **Step 5 (Expenditure Details)** ko Zilla Panchayat level par fetch karta hai.

---

## Folder Structure

```text
DataSracp JilaPanchayat/
│
├── config.py                                  ← MASTER CONFIG: DB, district filter, months, workers
├── run_zilla_panchayat_pipeline.py            ← MAIN SCRIPT: Saare steps sequentially chalata hai
│
├── Approved_Action_Plan_Report.py             ← STEP 1: District list & Action Plan fetcher
├── Voucher_Wise_Summary_Report_fast.py        ← STEP 2: Zilla Panchayat Voucher scraping logic (main)
├── M_ActionSoft_Photo_Uploaded_Report_fast.py ← STEP 3: Zilla Panchayat Photo Uploaded Report fetcher
├── View_Activity_Details_Report_fast.py       ← STEP 4: Activity Details scraping logic
├── Expenditure_Details_Report_fast.py         ← STEP 5: Expenditure Details scraping logic
├── rate_limiter.py                            ← Shared token-bucket rate limiter
│
└── mysql_connector/
    ├── __init__.py
    ├── Approved_Action_Plan_Report_DB.py      ← Step 1 DB: CREATE + INSERT + status update
    ├── Voucher_Wise_Summary_Report_DB.py      ← Step 2 DB: CREATE + INSERT + resume tracking
    ├── View_Activity_Details_Report_DB.py     ← Step 4 DB: 5 tables + INSERT (activity, fund, approvals, progress)
    ├── Expenditure_Details_Report_DB.py       ← Step 5 DB: expenditure table + INSERT
    └── M_ActionSoft_Photo_Uploaded_Report_DB.py ← Step 3 DB: photo report table + INSERT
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
| `VOUCHER_MONTHS` | e.g. `[4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2, 3]` |
| `TEST_MODE` | `True` for test run |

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
| `VOUCHER_*` | `Voucher_Wise_Summary_Report_fast.py` (Step 2) | Threads (`25`), Timeout (`20s`), Rate Limit (`20 req/s`), Batch (`500`) |
| `ACTIVITY_*` | `View_Activity_Details_Report_fast.py` (Step 4) | Threads (`20`), Timeout (`55s`), Rate Limit (`10 req/s`), Batch (`200`) |
| `EXPENDITURE_*` | `Expenditure_Details_Report_fast.py` (Step 5) | Threads (`10`), Timeout (`60s`), Rate Limit (`4 req/s`) |
| `PHOTO_*` | `M_ActionSoft_Photo_Uploaded_Report_fast.py` (Step 3) | Threads (`15`), Timeout (`25s`), Rate Limit (`8 req/s`), Batch (`300`) |

---

## Kaise Chalao (How to Run)

`config.py` set karne ke baad, poori pipeline ek command se chala do:

```bash
cd "DataSracp JilaPanchayat"
python run_zilla_panchayat_pipeline.py
```

### Pipeline Steps (Sequentially Executed)

| Step | Script | Description |
|------|--------|-------------|
| 1 | `Approved_Action_Plan_Report.py` | Unique districts fetch karta hai → `approved_action_plan_report` table |
| 2 | `Voucher_Wise_Summary_Report_fast.py` | Zilla Panchayat Voucher-wise payment data → `voucher_wise_summary_report` table |
| 3 | `M_ActionSoft_Photo_Uploaded_Report_fast.py` | Zilla Panchayat Photo upload data → `m_actionsoft_photo_uploaded_report` |
| 4 | `View_Activity_Details_Report_fast.py` | Activity details (5 tables) → DB |
| 5 | `Expenditure_Details_Report_fast.py` | Expenditure records → `view_activity_details_expenditure_details` |

---

## Progress Output Format (Real-time Out of 75 Total)

Logs mein clear `[District N/75]` display hota hai:

```text
Voucher-Wise Summary (Zilla Panchayat): 72 pending districts (3 already done out of 75 total)
[District 4/75] Finished Gautam Buddha Nagar (135) | Vouchers Saved: 1,075 | Empty: 0 | Failed: 0
[District 5/75] Finished Lucknow (102) | Vouchers Saved: 2,310 | Empty: 0 | Failed: 0
...
[District 75/75] Finished Varanasi (150) | Vouchers Saved: 1,840 | Empty: 0 | Failed: 0
```

---

## Zero Data Loss & Crash-Safe Architecture

Script ko kabhi bhi **`Ctrl+C`** se rokne par ya system crash hone par **0% Data Loss** aur **0 Duplicate Records** ki guarantee hai:

1. **Commit Priority Order:** Sabhi scripts mein pehle Actual Voucher/Activity Rows MySQL DB disk par Save (`conn.commit()`) hoti hain, aur Uske Baad hi Status Column (`get_voucher_details=1`, `get_photo_details=1`, `activity_details_fetched`, `expenditure_details_fetched`) update hota hai.
2. **Automatic Crash-Safe Resume:** Re-run karne par DB se pending items hi uthaye jaate hain. Pehle se complete/empty items dubara fetch nahi honge.
   * **Fetch Status Codes (Step 4 & 5):**
     * `0` = Pending (Not fetched yet)
     * `1` = Fetched and has data (Successful details found)
     * `2` = Fetched but empty (No data found on server)
3. **Duplicate Protection:** Sabhi MySQL tables par `UNIQUE KEY` + `INSERT IGNORE` laga hai, isliye duplicate records kabhi nahi banenge.
4. **Clean Ctrl+C Shutdown:** `Ctrl+C` dabane par bina kisi traceback error ke clean 1-line exit hota hai.

---

## Pipeline Reset Script (`reset_approved_plan.py` / `reset_pipeline.py`)

Agar aapko pipeline ko dobara run karna hai (jaise ki naye bills/photos check karne ke liye), toh pehle status flags ko reset karna hoga:

```bash
# Config.py ke DISTRICT_FILTER ke hisaab se reset karein
python reset_approved_plan.py

# Ya specific district reset karein:
python reset_approved_plan.py --district Agra

# Ya saare districts ek sath reset karein:
python reset_approved_plan.py --all

# Ya direct main pipeline se reset karein:
python run_zilla_panchayat_pipeline.py --reset-approved
```
*Yeh script `approved_action_plan_report` table me status flags (`get_voucher_details` aur `get_photo_details`) ko `0` par reset kar deti hai taaki pipeline poori tarah se dobara run ho sake (keeping existing records completely safe).*

---

## Pipeline Exit & Activity Query Details

### ⚡ Instant Terminal Exit (Ctrl+C)
Pipeline scripts me `os._exit(0)` implementation active hai. Jab aap terminal par **Ctrl+C** dabate hain, toh process background threads ya socket timeouts ka wait kiye bina **INSTANTLY (0.01 seconds me)** stop ho jata hai.

### 📌 Default Activity Query (`SELECT DISTINCT`)
`mysql_connector/Voucher_Wise_Summary_Report_DB.py` me `getActivityCodes()` aur `getExpenditurePendingActivities()` functions by default standard `SELECT DISTINCT` query use karte hain:
```python
SELECT DISTINCT activity_code, financial_year, district_code 
FROM voucher_wise_summary_report 
WHERE activity_details_fetched = 0 
  AND activity_code IS NOT NULL AND activity_code != ''
```





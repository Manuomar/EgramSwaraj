# Database & CSV/Excel Export Module (`download csv and db`)

Yeh module MySQL database se scraped data ko Excel (`.xlsx`), CSV (`.csv`), ya SQL dump (`.sql`) formats mein export aur format karne ke liye hai.

---

## Folder Structure

```text
download csv and db/
│
├── config.py                       ← MASTER CONFIG: DB settings, export format, target tables, filters
├── run_export_pipeline.py          ← MAIN PIPELINE RUNNER: Prominent banners + clean Ctrl+C handling
├── download_from_db.py             ← Database export engine (Multi-sheet Excel, CSV, Chunking)
│
├── formatted.py                    ← Excel formatting script (autofilters, colors, pivot summaries)
├── format_multi_sheet_in_input.py  ← Multi-sheet input formatter
├── formatting_general.py           ← General formatting helper
└── data/                           ← Exported files directory
```

---

## Configuration (`config.py`)

**Sirf `config.py` edit karein** — export ki saari settings yahan se control hoti hain:

```python
# Database Configuration
DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "",
    "database": "egram_all_data_2026_27",
    "port": 3306
}

# Export Format: "excel", "csv", or "sql"
EXPORT_FORMAT = "excel"

# Target Tables: "ALL" ya specific list of tables
TARGET_TABLE = [
    "approved_action_plan_report",
    "voucher_wise_summary_report",
    "voucher_wise_summary_report_payment",
    "m_actionsoft_photo_uploaded_report",
    "view_activity_details_activity_details",
    "view_activity_details_fund_allocation",
    "view_activity_details_technical_approval_details",
    "view_activity_details_administrative_approval_details",
    "view_activity_details_physical_progress_details",
    "view_activity_details_expenditure_details",
]

# District Filter: None / "Agra" / ["Agra", "Lucknow", "Kanpur"]
DISTRICT_FILTER = None

# Month Filter: None / "April" / ["April", "May", "June"]
MONTH_FILTER = None

# Date Range Filter: None / "YYYY-MM-DD"
# e.g., START_DATE = "2026-04-01"
#       END_DATE = "2026-04-15"
START_DATE = None
END_DATE = None

# Output directory
OUTPUT_DIR = "data"
```

---

## How to Run

Export pipeline chalane ke liye:

```bash
cd "download csv and db"
python run_export_pipeline.py
```

Ya fir direct database Exporter chalayein:

```bash
python download_from_db.py
```

---

## Features & Crash Protection

1. **Chunk-by-Chunk Fetching:** Badi tables (`100,000` rows per chunk) fetch karta hai taaki MySQL memory crash na ho.
2. **Multi-Sheet Excel Split:** Agar data Excel sheet limit (`1,000,000` rows) se bada ho, toh auto-split hokar `table_2`, `table_3` sheets ban jaate hain.
3. **Url Auto-conversion Disabled:** `xlsxwriter` URLs ko text ki tarah rakhta hai taaki Excel limit hit na ho.
4. **Clean Ctrl+C Exit:** Pipeline ko rokne par bina kisi error tracebacks ke 1-line exit hota hai.

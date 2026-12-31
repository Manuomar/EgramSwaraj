"""
master_config.py — AUTOMATION EGRAMSWARAJ MASTER CONFIGURATION
================================================================
Yeh single config file sabhi modules aur pipeline ko control karti hai:
  1. egram_scraper    (Scrapes villages, vouchers, activities, expenditures, photos)
  2. image_classifier (AI EfficientNet-B2 voucher image classification)
  3. report_sync      (Builds report_invoice_classification & tracks download dates)
  4. data_export      (Multi-sheet Excel workbook export on month-end/on-demand)

Bas yahi ek file edit karo — baaki sab auto-sync ho jaayega.

Usage & CLI Commands:
    python run_master.py                 # Full Pipeline (Scraper -> Classifier -> Report -> Auto-Export)
    python run_master.py --sync-status   # View Download tracker dashboard & voucher date range
    python run_master.py --status        # View Overall DB progress & scraping velocity summary
    python run_master.py --report-only   # Only build/refresh report_invoice_classification table
    python run_master.py --export        # Force export database to Excel now
    python run_master.py --scraper-only  # Run only scraper step
    python run_master.py --classifier-only # Run only image classification step
    python run_master.py --migrate       # Add/verify date tracking columns in DB
"""

import os
from datetime import datetime

# =====================================================================
# DYNAMIC DATE & FINANCIAL YEAR CALCULATION (Production-Ready)
# =====================================================================
# Yeh section current date ke hisaab se Financial Year aur Current/Previous
# Month ko automatically calculate karta hai, taaki production me manual edit na karna pade.
#
# Indian Financial Year rule (1st April se 31st March):
#   - Month 4 to 12 (April to December): FY = current_year (e.g. Sep 2026 -> FY 2026-27, FY="2026")
#   - Month 1 to 3  (January to March):  FY = current_year - 1 (e.g. Feb 2027 -> FY 2026-27, FY="2026")
#   - Har 1st April ko Financial Year automatically agle saal me switch ho jayega!

_now = datetime.now()
CURRENT_YEAR = _now.year
CURRENT_MONTH = _now.month

# Previous month calculation (1 -> 12, 2 -> 1, ..., 9 -> 8, etc.)
PREVIOUS_MONTH = 12 if CURRENT_MONTH == 1 else CURRENT_MONTH - 1

# Financial year start and end years
if CURRENT_MONTH >= 4:
    _fy_start_year = CURRENT_YEAR
else:
    _fy_start_year = CURRENT_YEAR - 1
_fy_end_year = _fy_start_year + 1

# Dynamic FY strings:
# e.g., for Sep 2026: FINANCIAL_YEAR = "2026", FY_LABEL = "2026-27", FY_DB_SUFFIX = "2026_27"
AUTO_FINANCIAL_YEAR = str(_fy_start_year)
FY_LABEL = f"{_fy_start_year}-{str(_fy_end_year)[-2:]}"
FY_DB_SUFFIX = f"{_fy_start_year}_{str(_fy_end_year)[-2:]}"
# AUTO_DATABASE = f"egram_village_all_data_{FY_DB_SUFFIX}"
AUTO_DATABASE = f"test_all_data_{FY_DB_SUFFIX}"

# Month names mapping
MONTH_NAMES = [
    "", "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December"
]
CURRENT_MONTH_NAME = MONTH_NAMES[CURRENT_MONTH]       # e.g., "September"
PREVIOUS_MONTH_NAME = MONTH_NAMES[PREVIOUS_MONTH]     # e.g., "August"

# =====================================================================
# DATABASE (shared across all modules)
# =====================================================================
# Active FY ke according DB automatically set ho jata hai:
# e.g., 2025-26 me 'egram_all_data_2025_26', 2026-27 me 'egram_all_data_2026_27'.
DATABASE = AUTO_DATABASE

DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "",
    "database": DATABASE,
    "port": 3306,
}

# =====================================================================
# WHAT TO RUN (master switches)
# =====================================================================
RUN_SCRAPER             = True    # Step 1: Scrape eGram website (villages + vouchers + activity + expenditure + photos)
RUN_IMAGE_CLASSIFIER    = True    # Step 2: Download & classify voucher images
RUN_REPORT_GENERATION   = True     # Step 3: Build report_invoice_classification & track download vs API live status
RUN_EXPORT              = False    # Step 4: Export DB tables to Excel (auto on month-end if AUTO_EXPORT_ENABLED)
RUN_FORMAT              = False   # Step 5: Format the exported Excel file

# =====================================================================
# CONTINUOUS AUTOMATION / AUTO-RESTART LOOP SETTINGS
# =====================================================================
# Jaise hi pipeline complete ho, kya automatically fir se run hone lage?
# Har cycle complete hote hi 'approved_action_plan_report' reset hokar agla cycle start hoga.
AUTO_RESTART_LOOP          = True    # True: Pipeline complete hote hi automatically fir se run karegi, False: Single run
AUTO_RESET_APPROVED_ACTION = True    # True: Har cycle ke baad approved_action_plan_report (get_voucher_details=0, get_photo_uploaded=0) reset kare
LOOP_DELAY_SECONDS         = 10      # Next cycle start hone se pehle cooldown wait time (seconds mein)
MAX_LOOP_ITERATIONS        = None    # None: Infinite continuous loop (24x7), ya integer (e.g. 10) to limit cycles

# =====================================================================
# SCRAPER SETTINGS (egram_scraper)
# =====================================================================
STATE_CODE         = "9"                   # 9 = Uttar Pradesh
FINANCIAL_YEAR     = AUTO_FINANCIAL_YEAR   # Auto: "2026" for FY 2026-27 (auto-updates every 1st April)
VILLAGE_FETCH_YEAR = "2025"   #AUTO_FINANCIAL_YEAR   # Defaults to active FY

# Kis district(s) ka data nikalna hai:
#   None                          -> poora state (UP)
#   "Agra"                        -> sirf ek district
#   ["Agra", "Lucknow", "Kanpur"] -> multiple districts
SCRAPER_DISTRICT_FILTER = None

# ---------------------------------------------------------------------
# SCRAPING MODES (Choose what fits your daily/batch run):
# ---------------------------------------------------------------------
# 1. DAILY UPDATE MODE (Recommended for Roz ka run):
#    - VOUCHER_MONTHS = [PREVIOUS_MONTH, CURRENT_MONTH] (e.g. [8, 9] for Aug-Sep)
#    - FRESH_SCRAPE_START = True (Har village me new vouchers check karega; INSERT IGNORE se purana data duplicate nahi hoga)
#    - SKIP_STEP1_IF_VILLAGES_EXIST = True (Village list already DB me hai toh Step 1 skip karke time bachega)
#
# 2. FULL 1-TIME RESUME MODE (Jab poora saal ya 1-time poora data fetch karna ho):
#    - VOUCHER_MONTHS = [4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2, 3]
#    - FRESH_SCRAPE_START = False (Jo villages ho gaye unhe skip karega)
#
# 3. SPECIFIC DATE FILTER:
#    - VOUCHER_DATE_FILTER = "31/08/2026" ya ["30/08/2026", "31/08/2026"]
# ---------------------------------------------------------------------

# Months to pull vouchers for (Financial year months, April=4 ... March=3)
# DYNAMIC: Current Month & Previous Month (Production-ready)
# E.g.:
#   - September (9) me: [8, 9] (August & September)
#   - January (1)   me: [12, 1] (December & January)
#   - February (2)  me: [1, 2] (January & February)
#
# Special April handling:
# April (month 4) me naya Financial Year shuru hota hai. Portal me naye FY ka month 3 = March next year (future) hota hai.
# APRIL_INCLUDE_PREV_MONTH = False se April me sirf [4] pull hoga. True karne par [3, 4] pull hoga.
APRIL_INCLUDE_PREV_MONTH = False

if CURRENT_MONTH == 4 and not APRIL_INCLUDE_PREV_MONTH:
    VOUCHER_MONTHS = [CURRENT_MONTH]
else:
    VOUCHER_MONTHS = [PREVIOUS_MONTH, CURRENT_MONTH]

# Agar kisi din manually poore saal ka scrape karna ho toh uncomment karein:
# VOUCHER_MONTHS = [4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2, 3]

# Skip Step 1 (village fetch) if approved_action_plan_report already has data (saves network calls)
# SKIP_STEP1_IF_VILLAGES_EXIST = False
SKIP_STEP1_IF_VILLAGES_EXIST = True

# Start a fresh scrape check on every run:
# - True : DAILY UPDATE MODE — checks villages for new/updated vouchers in specified VOUCHER_MONTHS (zero duplicates in DB due to INSERT IGNORE).
# - False: RESUME MODE — skips already completed villages entirely.
FRESH_SCRAPE_START = False 

# Voucher date filter — only download vouchers matching these dates.
# Format: None (all dates), or "DD/MM/YYYY" (e.g. "31/08/2026"), or a list (e.g. ["30/08/2026", "31/08/2026"])
VOUCHER_DATE_FILTER = None

# Test mode (pehli baar test karo — sirf 1 block)
TEST_MODE        = True
TEST_BLOCK_LIMIT = 1

# --- Voucher Fetch Tuning (Production Safe for 24x7 Continuous Run) ---
VOUCHER_MAX_WORKERS        = 25      # 25-30 threads: Portal block / 429 errors se bachata hai
VOUCHER_DETAIL_WORKERS     = 75      # Shared pool workers for voucher detail page and month fetching
VOUCHER_REQUEST_TIMEOUT    = 35      # Seconds per HTTP request
VOUCHER_MAX_RETRIES        = 4       # Retry attempts per failed request
VOUCHER_RETRY_BACKOFF      = 2       # Exponential backoff base
VOUCHER_REQUESTS_PER_SEC   = 50.0    # Token bucket rate limit (10.0 req/s safe for server)
VOUCHER_BURST              = 50      # Token bucket burst capacity
VOUCHER_INSERT_BATCH_SIZE  = 500     # Batch insert

# --- Activity Details Tuning ---
ACTIVITY_MAX_WORKERS       = 50#8
ACTIVITY_REQUEST_TIMEOUT   = 75
ACTIVITY_MAX_RETRIES       = 5
ACTIVITY_RETRY_BACKOFF     = 3 
ACTIVITY_REQUESTS_PER_SEC  = 30#4.0
ACTIVITY_BURST             = 30#4
ACTIVITY_INSERT_BATCH_SIZE = 300

# --- Expenditure Details Tuning ---
EXPENDITURE_MAX_WORKERS      = 50 #8
EXPENDITURE_REQUEST_TIMEOUT  = 60
EXPENDITURE_MAX_RETRIES      = 4
EXPENDITURE_RETRY_BACKOFF    = 3
EXPENDITURE_REQUESTS_PER_SEC = 30.0#7.0
EXPENDITURE_BURST            = 30#7
EXPENDITURE_INSERT_BATCH_SIZE = 300

# --- Photo Upload Tuning ---
PHOTO_MAX_WORKERS       = 30
PHOTO_REQUEST_TIMEOUT   = 25
PHOTO_MAX_RETRIES       = 4
PHOTO_RETRY_BACKOFF     = 2
PHOTO_REQUESTS_PER_SEC  = 20.0
PHOTO_BURST             = 20
PHOTO_INSERT_BATCH_SIZE = 300

# Expenditure Fetch & Date Tracking:
# - Automatically updates 'expenditure_details_fetched' (1=Done, 2=Empty) and records exact timestamp in 'expenditure_fetched_date'.
# - Set FORCE_EXPENDITURE_UPDATE = True only if you want to force re-fetch already fetched expenditure data.
FORCE_EXPENDITURE_UPDATE = False

# =====================================================================
# IMAGE CLASSIFIER SETTINGS (image_classifier)
# =====================================================================
# Inputs format details:
# Kis month(s) ka image classify karna hai:
#   - [PREVIOUS_MONTH_NAME, CURRENT_MONTH_NAME]   -> Dynamic: Sirf current aur previous month (e.g. ["August", "September"])
#   - None                                        -> Sabhi pending images process karein (koii filter nahi)
#   - "August" / ["August", "September"]          -> Specific manual month(s)
CLASSIFIER_MONTH    = [PREVIOUS_MONTH_NAME, CURRENT_MONTH_NAME]
CLASSIFIER_DISTRICT = None            # Kis district(s) ka image classify karna hai (e.g., "Agra" ya ["Agra", "Lucknow"])
CLASSIFIER_EXCEPT_DISTRICT = None     # Kis district(s) ko process karne se SKIP/EXCLUDE karna hai (e.g., "Agra" ya ["Agra", "Lucknow"])

# Model paths — local Model_to_process_img folder inside Automation_EgramSwaraj
_LOCAL_MODEL_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "Model_to_process_img"
)
MODEL_PATH     = os.path.join(_LOCAL_MODEL_DIR, "best_model.pth")
LABEL_MAP_PATH = os.path.join(_LOCAL_MODEL_DIR, "label_map.json")

# Download directory for images
CLASSIFIER_DOWNLOAD_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "image_classifier", "downloaded_images"
)

# Image processing settings
IMAGES_TO_PROCESS     = None       # Process hone wali images ki max limit (None = unlimited/sabhi pending images process karein, e.g., 100 for testing only)
DOWNLOAD_TIMEOUT      = 30
DOWNLOAD_RETRIES      = 3
MAX_IMAGE_SIZE        = 5 * 1024 * 1024
MODEL_NAME            = "efficientnet_b2"
IMG_SIZE              = 260
CLASSIFIER_BATCH_SIZE = 16
BATCH_TIMEOUT         = 0.1
DROPOUT               = 0.3
CONFIDENCE_THRESHOLD  = 60
ENABLE_TTA            = True
TTA_VIEWS             = 5
USE_CENTER_CROP       = True
CONFIDENCE_MARGIN     = 15.0
OTHER_OVERRIDE_THRESHOLD = 20.0
DEVICE                = None
DB_FETCH_BATCH_SIZE   = 400
BASE_WHERE_CLAUSE     = "file_url IS NOT NULL AND file_url != ''"
SAVE_CSV              = False
CSV_FILE              = "classification_results_month_wise.csv"
USE_THREADING         = True
CLASSIFIER_MAX_WORKERS = 40

# =====================================================================
# DATA EXPORT SETTINGS (data_export)
# =====================================================================
# Output formats to export. Supported formats:
#   - "excel"  : Combined Excel workbook with multiple sheets
#   - "csv"    : One CSV file per table
#   - "db"     : SQLite database file (.db) containing all tables
#   - "sql"    : SQL dump file (.sql) containing INSERT statements
# You can specify a single format string (e.g., "excel"), a list (e.g., ["excel", "csv", "db"]),
# or a comma-separated string (e.g., "excel, csv, db") to export multiple formats.
EXPORT_FORMAT = "excel"

EXPORT_TABLES = [
    "report_invoice_classification",
    # "data_sync_tracker",
    # "approved_action_plan_report",
    # "voucher_wise_summary_report",
    # "voucher_wise_summary_report_payment",
    # "m_actionsoft_photo_uploaded_report",
    # "view_activity_details_activity_details",
    # "view_activity_details_fund_allocation",
    # "view_activity_details_technical_approval_details",
    # "view_activity_details_administrative_approval_details",
    # "view_activity_details_physical_progress_details",
    # "view_activity_details_expenditure_details",
    # "image_classification_results",
]

EXPORT_DISTRICT_FILTER = None   # None = all districts
EXPORT_MONTH_FILTER    = None   # None = all months
EXPORT_START_DATE      = None
EXPORT_END_DATE        = None
EXPORT_OUTPUT_DIR      = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
EXCEL_MAX_ROWS_PER_SHEET = 1_000_000
FETCH_CHUNK_SIZE       = 100_000

# Which formatter to run after export
# Options: "format_multi_sheet_in_input" or "formatted" or None (skip formatting)
FORMAT_SCRIPT = None

# =====================================================================
# AUTO EXPORT (Month End)
# =====================================================================
AUTO_EXPORT_ENABLED = True
AUTO_EXPORT_DAY     = 28    # Is day ko auto export trigger hoga (28 = safe for all months)

# =====================================================================
# DATE TRACKING (approved_action_plan_report)
# =====================================================================
ENABLE_DATE_TRACKING = True   # Add voucher_fetched_date column for daily tracking

# =====================================================================
# API SERVER & PRODUCTION URL SETTINGS (api_server.py)
# =====================================================================
API_HOST = os.getenv("API_HOST", "0.0.0.0")
API_PORT = int(os.getenv("API_PORT", 8000))

# Production / Public Base URL:
# Jab live server par deploy karein, toh yahan apna live domain ya server IP daalein:
# Example: "https://api.yourdomain.com" ya "http://192.168.1.50:8000"
# Ya environment variable se bhi set kar sakte hain: set API_BASE_URL=https://api.yourdomain.com
API_BASE_URL = os.getenv("API_BASE_URL", f"http://localhost:{API_PORT}").rstrip("/")

# CORS Allowed Origins (Production me specific domain daal sakte hain ya ["*"] for all):
API_CORS_ORIGINS = ["*"]



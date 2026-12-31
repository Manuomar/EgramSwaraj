"""
config.py — MASTER CONFIGURATION FOR BLOCK PANCHAYAT MODULE
================================================================
All settings for DataScrap blockPanchayat are centralized here.
"""

# =============================================================
# DATABASE CONFIGURATION
# =============================================================
DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "",
    "database": "test_egram",
    "port": 3306
}

# =============================================================
# STATE & YEAR CONFIGURATION
# =============================================================
STATE_CODE = "9"            # 9 = Uttar Pradesh
FINANCIAL_YEAR = "2026"     # FY 2026-27
BLOCK_FETCH_YEAR = "2026"   

# =============================================================
# DISTRICT FILTER — 3 Options:
#   None                          -> All blocks across UP state
#   "Agra"                        -> Sirf Agra district ke blocks
#   ["Agra", "Lucknow", "Kanpur"] -> Selected districts ke blocks (list)
# =============================================================
DISTRICT_FILTER =  None

# ---- Voucher Fetch Settings ----
# Months to pull vouchers for (financial year months, April=4 ... March=3)
# VOUCHER_MONTHS = [5,6,7,8,9,10,11,12,1,2,3]
VOUCHER_MONTHS = [8]

# ---- Test Mode Settings ----
TEST_MODE = True
TEST_BLOCK_LIMIT = 1

# =============================================================
# TUNABLE SETTINGS — Voucher_Wise_Summary_Report_fast.py
# =============================================================
VOUCHER_MAX_WORKERS        = 70     # Thread count for parallel block fetching
VOUCHER_REQUEST_TIMEOUT    = 30     # Seconds per HTTP request
VOUCHER_MAX_RETRIES        = 4      # Retry attempts per failed request
VOUCHER_RETRY_BACKOFF      = 2      # Seconds wait between retries
VOUCHER_REQUESTS_PER_SEC   = 40.0   # Max HTTP requests per second
VOUCHER_BURST              = 40     # Token bucket burst capacity
VOUCHER_INSERT_BATCH_SIZE  = 500    # Voucher records batch size before DB insert

# =============================================================
# TUNABLE SETTINGS — View_Activity_Details_Report_fast.py
# =============================================================
ACTIVITY_MAX_WORKERS       = 50      # Thread count for parallel activity fetching
ACTIVITY_REQUEST_TIMEOUT   = 75     # Seconds
ACTIVITY_MAX_RETRIES       = 5      # Retry attempts per failed request
ACTIVITY_RETRY_BACKOFF     = 3      # Seconds wait between retries
ACTIVITY_REQUESTS_PER_SEC  = 35.0    # Max HTTP requests per second
ACTIVITY_BURST             = 35      # Token bucket burst capacity
ACTIVITY_INSERT_BATCH_SIZE = 500    # Activity records batch size before DB insert

# =============================================================
# TUNABLE SETTINGS — Expenditure_Details_Report_fast.py
# =============================================================
EXPENDITURE_MAX_WORKERS      = 50    # Thread count
EXPENDITURE_REQUEST_TIMEOUT  = 75   # Seconds
EXPENDITURE_MAX_RETRIES      = 5    # Retry attempts per failed request
EXPENDITURE_RETRY_BACKOFF    = 3    # Seconds
EXPENDITURE_REQUESTS_PER_SEC = 40.0  # Max HTTP requests per second
EXPENDITURE_BURST            = 40    # Token bucket burst capacity
EXPENDITURE_INSERT_BATCH_SIZE = 300  # Expenditure records batch size before DB insert

# =============================================================
# TUNABLE SETTINGS — M_ActionSoft_Photo_Uploaded_Report_fast.py
# =============================================================
PHOTO_MAX_WORKERS       = 20    # Thread count for parallel block photo fetching
PHOTO_REQUEST_TIMEOUT    = 25    # Seconds
PHOTO_MAX_RETRIES        = 4     # Retry attempts per failed request
PHOTO_RETRY_BACKOFF      = 2     # Seconds wait between retries
PHOTO_REQUESTS_PER_SEC  = 8.0   # Max HTTP requests per second
PHOTO_BURST             = 8     # Token bucket burst capacity
PHOTO_INSERT_BATCH_SIZE = 300   # Photo records batch size before DB insert

# Legacy alias
MAX_WORKERS = VOUCHER_MAX_WORKERS

# =============================================================
# EXPENDITURE FETCH & DATE TRACKING CONFIGURATION
# =============================================================
# Automatically updates 'expenditure_details_fetched' (1=Done, 2=Empty) and records exact timestamp in 'expenditure_fetched_date'.
# Set FORCE_EXPENDITURE_UPDATE = True only if you want to force re-fetch already fetched expenditure data.
FORCE_EXPENDITURE_UPDATE = False

# =============================================================
# CONTINUOUS SCRAPING / AUTO-RESTART LOOP
# =============================================================
# Jaise hi pipeline complete ho, kya automatically approved_action reset hokar dobara run kare?
AUTO_RESTART_LOOP          = False    # True: Script complete hote hi continuously dobara run hogi, False: Ek baar run hokar exit
AUTO_RESET_APPROVED_ACTION = False    # True: Har cycle ke baad approved_action_plan_report (get_voucher_details=0, get_photo_details=0) reset kare
LOOP_DELAY_SECONDS         = 10      # Next cycle start hone se pehle cooldown wait time (seconds mein)
MAX_LOOP_ITERATIONS        = None    # None: Infinite continuous loop, ya integer (e.g. 10) to limit cycles


"""
config.py
======================================
Configuration file for the Zilla Panchayat pipeline.
Modify these parameters to change how the pipeline runs without editing the scripts.
"""

# ---- Database Configuration ----
DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "",           # <-- apna MySQL/phpMyAdmin password daalo agar blank nahi hai
    "database": "test_egram", # <-- apna database naam yahan set karo
}

# ---- Global Pipeline Settings ----
STATE_CODE = "9"              # 9 is typically UP
FINANCIAL_YEAR = "2026"       # e.g., "2026" for 2026-2027
DISTRICT_FETCH_YEAR = "2025"  # 2026 action plan is empty, use 2025 to fetch districts

# Kis district(s) ka data nikalna hai — teen options:
#   None                          → poora state (UP)
#   "Agra"                        → sirf ek district
#   ["Agra", "Lucknow", "Kanpur"] → multiple districts (list)
DISTRICT_FILTER = None

# ---- Voucher Fetch Settings ----
# Months to pull vouchers for (financial year months, April=4 ... March=3)
VOUCHER_MONTHS = [8]  
# VOUCHER_MONTHS = [4,5,6,7,8,9,10,11,12,1,2,3]  

# ---- Test Mode Settings (For Step 1 mostly) ----
TEST_MODE = True
TEST_BLOCK_LIMIT = 1

# =============================================================
# TUNABLE SETTINGS — Voucher_Wise_Summary_Report_fast.py
# =============================================================
VOUCHER_MAX_WORKERS        = 75     # Thread count for parallel voucher detail fetching
VOUCHER_REQUEST_TIMEOUT    = 20     # Seconds per HTTP request
VOUCHER_MAX_RETRIES        = 4      # Retry attempts per failed request
VOUCHER_RETRY_BACKOFF      = 2      # Seconds wait between retries
VOUCHER_REQUESTS_PER_SEC   = 50.0   # Max HTTP requests per second (token bucket rate)
VOUCHER_BURST              = 50     # Token bucket burst capacity
VOUCHER_INSERT_BATCH_SIZE  = 500    # Voucher records batch size before DB insert

# =============================================================
# TUNABLE SETTINGS — View_Activity_Details_Report_fast.py
# =============================================================
ACTIVITY_MAX_WORKERS       = 20 #8      # Thread count for parallel activity fetching
ACTIVITY_REQUEST_TIMEOUT   = 75     # Seconds
ACTIVITY_MAX_RETRIES       = 5      # Retry attempts per failed request
ACTIVITY_RETRY_BACKOFF     = 3      # Seconds wait between retries
ACTIVITY_REQUESTS_PER_SEC  = 15.0 #3.0    # Max HTTP requests per second
ACTIVITY_BURST             = 15 #4      # Token bucket burst capacity
ACTIVITY_INSERT_BATCH_SIZE = 200    # Activity records batch size before DB insert

# =============================================================
# TUNABLE SETTINGS — Expenditure_Details_Report_fast.py
# =============================================================
EXPENDITURE_MAX_WORKERS      = 20 #8    # Thread count
EXPENDITURE_REQUEST_TIMEOUT  = 75   # Seconds
EXPENDITURE_MAX_RETRIES      = 5    # Retry attempts per failed request
EXPENDITURE_RETRY_BACKOFF    = 3    # Seconds
EXPENDITURE_REQUESTS_PER_SEC = 15.0 #3.0  # Max HTTP requests per second
EXPENDITURE_BURST            = 15 #4    # Token bucket burst capacity
EXPENDITURE_INSERT_BATCH_SIZE = 300  # Expenditure records batch size before DB insert

# =============================================================
# TUNABLE SETTINGS — M_ActionSoft_Photo_Uploaded_Report_fast.py
# =============================================================
PHOTO_MAX_WORKERS       = 15    # Thread count for parallel district fetching
PHOTO_REQUEST_TIMEOUT   = 25    # Seconds per HTTP request
PHOTO_MAX_RETRIES       = 4     # Retry attempts per failed request
PHOTO_RETRY_BACKOFF     = 2     # Seconds wait between retries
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
AUTO_RESET_APPROVED_ACTION = False   # True: Har cycle ke baad approved_action_plan_report (get_voucher_details=0, get_photo_details=0) reset kare
LOOP_DELAY_SECONDS         = 10      # Next cycle start hone se pehle cooldown wait time (seconds mein)
MAX_LOOP_ITERATIONS        = None    # None: Infinite continuous loop, ya integer (e.g. 10) to limit cycles


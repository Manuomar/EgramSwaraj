"""
config.py
======================================
Configuration file for the Voucher Module pipeline.
Modify these parameters to change how the pipeline runs without editing the scripts.
"""

# ---- Database Configuration ----
DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "",           # <-- apna MySQL/phpMyAdmin password daalo agar blank nahi hai
    "database": "test_egram", # <-- apna database naam yahan set karo
    # "database": "egram_all_data_2025_26", # <-- apna database naam yahan set karo
}

# ---- Global Pipeline Settings ----
STATE_CODE = "9"              # 9 is typically UP
FINANCIAL_YEAR = "2026"       # e.g., "2026" for 2026-2027
# FINANCIAL_YEAR = "2025"       # e.g., "2026" for 2026-2027
VILLAGE_FETCH_YEAR = "2025"   # 2026 action plan is empty, so use 2025 to fetch villages

# Kis district(s) ka data nikalna hai — teen options:
#   None                          → poora state (UP)
#   "Agra"                        → sirf ek district
#   ["Agra", "Lucknow", "Kanpur"] → multiple districts (list) 
DISTRICT_FILTER = None
# DISTRICT_FILTER = ["Hardoi", "Kannauj", "Kaushambi","Kanpur Nagar","Kanpur Dehat","Kasganj","Kaushambi","Kheri (Lakhimpur Kheri)","Kushinagar","Etawah","Farrukhabad", "Firozabad", "Gautam Buddha Nagar", "Ghaziabad", "Gonda", "Gorakhpur","Hathras","Hamirpur","Hamirpur","Hapur","Kaushambi","Kaushambi","Kaushambi",]
# DISTRICT_FILTER = ["Fatehpur","Firozabad", "Gautam Buddha Nagar", "Ghaziabad", "Gonda", "Gorakhpur"]

# ---- Voucher Fetch Settings ----
# Months to pull vouchers for (financial year months, April=4 ... March=3)
# VOUCHER_MONTHS = [4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2, 3] 
VOUCHER_MONTHS = [9]  # (financial yr - 2026-27)
# VOUCHER_MONTHS =[4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2, 3] # (financial yr - 2026-27)
# [4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2, 3] for complete year

# ---- Test Mode Settings (For Step 1 mostly) ----
# Pehli baar chalate waqt True rakho — 1 block test
TEST_MODE = True
TEST_BLOCK_LIMIT = 1

# =============================================================
# TUNABLE SETTINGS — Voucher_Wise_Summary_Report_fast.py
# =============================================================
VOUCHER_MAX_WORKERS        = 35      # Thread count: village-level workers
VOUCHER_DETAIL_WORKERS     = 150     # Shared pool for all voucher detail + month fetches
VOUCHER_REQUEST_TIMEOUT    = 20      # Seconds per HTTP request (dead requests jaldi fail hongi)
VOUCHER_MAX_RETRIES        = 3       # Retry attempts per failed request
VOUCHER_RETRY_BACKOFF      = 1       # Seconds wait between retries (multiplied by attempt no.)
VOUCHER_REQUESTS_PER_SEC   = 100.0   # Max HTTP requests per second (token bucket rate)
VOUCHER_BURST              = 100     # Token bucket burst capacity
VOUCHER_INSERT_BATCH_SIZE  = 800     # Voucher records batch karne ke baad DB insert
 
# =============================================================
# TUNABLE SETTINGS — View_Activity_Details_Report_fast.py
# =============================================================
ACTIVITY_MAX_WORKERS       = 50 #8     # Thread count for parallel activity fetching
ACTIVITY_REQUEST_TIMEOUT   = 75     # Seconds (activity pages slow hoti hain)
ACTIVITY_MAX_RETRIES       = 5      # Retry attempts per failed request
ACTIVITY_RETRY_BACKOFF     = 3      # Seconds wait between retries
ACTIVITY_REQUESTS_PER_SEC  = 30.0    # Max HTTP requests per second
ACTIVITY_BURST             = 30 #4     # Token bucket burst capacity
ACTIVITY_INSERT_BATCH_SIZE = 200    # Activity records batch size before DB insert

# =============================================================
# TUNABLE SETTINGS — Expenditure_Details_Report_fast.py
# =============================================================
EXPENDITURE_MAX_WORKERS      = 70#10    # Thread count (expenditure server slow hai)
EXPENDITURE_REQUEST_TIMEOUT  = 60   # Seconds (slow govt server ke liye timeout badha hai)
EXPENDITURE_MAX_RETRIES      = 4    # Retry attempts per failed request
EXPENDITURE_RETRY_BACKOFF    = 3    # Seconds (timeout ke baad zyada wait)
EXPENDITURE_REQUESTS_PER_SEC = 50.0 #7  # Max HTTP requests per second (conservative)
EXPENDITURE_BURST            = 50    # Token bucket burst capacity
EXPENDITURE_INSERT_BATCH_SIZE = 300  # Expenditure records batch size before DB insert

# =============================================================
# TUNABLE SETTINGS — M_ActionSoft_Photo_Uploaded_Report_fast.py
# =============================================================
PHOTO_MAX_WORKERS       = 25    # Thread count for parallel village fetching
PHOTO_REQUEST_TIMEOUT   = 25    # Seconds per HTTP request
PHOTO_MAX_RETRIES       = 4     # Retry attempts per failed request
PHOTO_RETRY_BACKOFF     = 2     # Seconds wait between retries
PHOTO_REQUESTS_PER_SEC  = 8.0   # Max HTTP requests per second
PHOTO_BURST             = 8     # Token bucket burst capacity
PHOTO_INSERT_BATCH_SIZE = 300   # Photo records batch size before DB insert

# Legacy alias (used by some older scripts that read config.MAX_WORKERS directly)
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
AUTO_RESET_APPROVED_ACTION = False    # True: Har cycle ke baad approved_action_plan_report (get_voucher_details=0, get_photo_uploaded=0) reset kare
LOOP_DELAY_SECONDS         = 10      # Next cycle start hone se pehle cooldown wait time (seconds mein)
MAX_LOOP_ITERATIONS        = None    # None: Infinite continuous loop, ya integer (e.g. 10) to limit cycles
"""
python reset_pipeline.py
===================================================
Helper script to reset database flags for the Gram Panchayat scraper (DataScrap EgramSwaraj).
Sets get_voucher_details = 0 and get_photo_uploaded = 0 in approved_action_plan_report
so the scraper can be run again to fetch updates.
"""

import sys
import os

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from reset_approved_plan import reset_flags, main

if __name__ == "__main__":
    main()

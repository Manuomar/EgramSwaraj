"""
run_photo_uploaded.py
======================================
This script runs the Photo Uploaded details extraction process for the voucher module.
"""

import config
from M_ActionSoft_Photo_Uploaded_Report_fast import extractData

if __name__ == "__main__":
    print("Starting Photo Uploaded Details Extraction for Voucher Module...")
    try:
        extractData(district_filter=config.DISTRICT_FILTER)
        print("Successfully finished Photo Uploaded Details Extraction.")
    except KeyboardInterrupt:
        print("\n[STOP] Script forcefully interrupted by user! Exiting immediately...")
        import os
        os._exit(1)
    except Exception as e:
        print(f"\nAn error occurred: {e}")

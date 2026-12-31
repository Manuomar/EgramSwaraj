"""
run_expenditure_details.py
======================================
This script runs the Expenditure Details extraction process for the voucher module.
"""

import config
from Expenditure_Details_Report_fast import extractData

if __name__ == "__main__":
    print("Starting Expenditure Details Extraction for Voucher Module...")
    try:
        extractData(district_filter=config.DISTRICT_FILTER)
        print("Successfully finished Expenditure Details Extraction.")
    except KeyboardInterrupt:
        print("\n[STOP] Script forcefully interrupted by user! Exiting immediately...")
        import os
        os._exit(1)
    except Exception as e:
        print(f"\nAn error occurred: {e}")

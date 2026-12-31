"""
python reset_pipeline.py
===================================================
Helper script to reset database flags for the Gram Panchayat scraper (DataScrap EgramSwaraj).
Sets get_voucher_details = 0 and get_photo_uploaded = 0 in approved_action_plan_report
so the scraper can be run again to fetch updates.
"""

import mysql.connector
import sys
import os

# Add directory to sys.path to import config
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import config

def reset_flags():
    print("=" * 65)
    print("          GRAM PANCHAYAT PIPELINE RESET SCRIPT       ")
    print(f"  Target Database: {config.DB_CONFIG['database']}")
    print("=" * 65)
    
    try:
        conn = mysql.connector.connect(**config.DB_CONFIG)
        cursor = conn.cursor()
        
        print("Resetting village status flags in 'approved_action_plan_report'...")
        cursor.execute("UPDATE approved_action_plan_report SET get_voucher_details = 0, get_photo_uploaded = 0")
        village_count = cursor.rowcount
        conn.commit()
        
        cursor.close()
        conn.close()
        
        print(f"  [OK] Successfully reset flags for {village_count} villages.")
        print("\n[SUCCESS] Reset complete! Now you can run the pipeline using:")
        print("    python run_full_pipeline.py")
        print("=" * 65)
        
    except Exception as e:
        print(f"\n[ERROR] Failed to reset database flags: {e}")
        print("=" * 65)

if __name__ == "__main__":
    reset_flags()

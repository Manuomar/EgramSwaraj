"""
reset_approved_plan.py
===================================================
Script to reset tracking status flags (get_voucher_details = 0, get_photo_details = 0)
in the 'approved_action_plan_report' table for Zilla Panchayat.

Usage:
    python reset_approved_plan.py                 # Uses DISTRICT_FILTER from config.py
    python reset_approved_plan.py --all           # Resets all districts regardless of config
    python reset_approved_plan.py --district Agra # Resets only specified district
"""

import sys
import os
import argparse

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import config
from mysql_connector import Approved_Action_Plan_Report_DB


def reset_flags(district_filter=None, reset_all=False):
    print("=" * 65)
    print("      ZILLA PANCHAYAT - APPROVED PLAN TRACK RESET SCRIPT     ")
    print(f"  Target Database: {config.DB_CONFIG['database']}")

    if reset_all:
        target_district = None
        print("  Filter Mode    : ALL DISTRICTS (--all specified)")
    elif district_filter is not None:
        target_district = district_filter
        print(f"  Filter Mode    : DISTRICT -> {target_district}")
    else:
        target_district = getattr(config, "DISTRICT_FILTER", None)
        if target_district:
            print(f"  Filter Mode    : DISTRICT -> {target_district} (from config.py)")
        else:
            print("  Filter Mode    : ALL DISTRICTS (no filter configured)")

    print("=" * 65)

    try:
        updated = Approved_Action_Plan_Report_DB.resetFlags(district_filter=target_district)
        print(f"  [OK] Successfully reset flags for {updated} district(s) in 'approved_action_plan_report'.")
        print("\n[SUCCESS] Tracking reset complete! Now you can run the pipeline:")
        print("    python run_zilla_panchayat_pipeline.py")
        print("=" * 65)
        return updated
    except Exception as e:
        print(f"\n[ERROR] Failed to reset approved plan flags: {e}")
        print("=" * 65)
        return 0


def main():
    parser = argparse.ArgumentParser(description="Reset Approved Action Plan tracking flags (Zilla Panchayat)")
    parser.add_argument("--district", type=str, default=None, help="Reset only specific district")
    parser.add_argument("--all", action="store_true", help="Reset all districts unconditionally")
    args = parser.parse_args()

    reset_flags(district_filter=args.district, reset_all=args.all)


if __name__ == "__main__":
    main()

"""
run_zilla_panchayat_pipeline.py
===================================================
Main entry point for scraping Zilla Panchayat data.
This will:
  1. Fetch all districts and save them to the DB.
  2. Fetch vouchers for each district that hasn't been fetched yet.
  3. Fetch M_ActionSoft Photo Upload data for each district.
  4. Fetch Activity Details for each activity from voucher table.
  5. Generate Activity-wise Expenditure Report (aggregated from voucher table).

Supports continuous auto-restart loop with automatic 'approved_action_plan_report'
reset (get_voucher_details=0, get_photo_details=0) between cycles.
"""

import os
import sys
import time
import argparse

import config
import reset_pipeline
import Approved_Action_Plan_Report
import Voucher_Wise_Summary_Report_fast
import M_ActionSoft_Photo_Uploaded_Report_fast
import View_Activity_Details_Report_fast
import Expenditure_Details_Report_fast


def run_pipeline_cycle(cycle=1, should_loop=False):
    """Run one complete cycle of the 5-step Zilla Panchayat scraping pipeline."""
    print("=" * 70)
    print("      ZILLA PANCHAYAT - DATA EXTRACTION PIPELINE    ")
    if should_loop:
        print(f"  CYCLE #{cycle} (Auto-Restart Loop: ACTIVE)")
    else:
        print("  RUN MODE: Single Execution")
    print(f"  Financial Year: {config.FINANCIAL_YEAR}")
    print(f"  District Filter: {config.DISTRICT_FILTER}")
    if getattr(config, "TEST_MODE", False):
        print(f"  TEST MODE: ACTIVE (first {getattr(config, 'TEST_BLOCK_LIMIT', 1)} district(s) only)")
    print(f"  Target DB: {config.DB_CONFIG['database']}")
    print("=" * 70)

    start_time = time.time()

    steps = [
        ("STEP 1: Fetching Action Plan Report", lambda: Approved_Action_Plan_Report.extractAndInsertData(district_filter=config.DISTRICT_FILTER)),
        ("STEP 2: Fetching Voucher Wise Summary", lambda: Voucher_Wise_Summary_Report_fast.extractData(district_filter=config.DISTRICT_FILTER)),
        ("STEP 3: Fetching Photo Uploaded Report", lambda: M_ActionSoft_Photo_Uploaded_Report_fast.extractData(district_filter=config.DISTRICT_FILTER)),
        ("STEP 4: Fetching View Activity Details", lambda: View_Activity_Details_Report_fast.extractData(district_filter=config.DISTRICT_FILTER)),
        ("STEP 5: Fetching Expenditure Details", lambda: Expenditure_Details_Report_fast.extractData(district_filter=config.DISTRICT_FILTER)),
    ]

    for title, func in steps:
        print("\n" + "=" * 70)
        print(f"  >>> STARTING PIPELINE {title}")
        print("=" * 70 + "\n")
        step_start = time.time()
        try:
            func()
            elapsed = time.time() - step_start
            print("\n" + "=" * 70)
            print(f"  <<< COMPLETED PIPELINE {title} (Elapsed: {elapsed:.2f} seconds)")
            print("=" * 70 + "\n")
        except KeyboardInterrupt:
            raise
        except Exception as e:
            print(f"\n[ERROR in {title}]: {e}")
            print("Pipeline step encountered an error. Continuing to next step...")

    end_time = time.time()
    total_time = end_time - start_time
    print("=" * 70)
    print(f"  CYCLE #{cycle} COMPLETED IN {total_time:.2f} SECONDS ({total_time/60:.1f} MINUTES)")
    print("=" * 70)
    return True


def run_pipeline():
    """Backwards compatibility helper."""
    return run_pipeline_cycle(cycle=1, should_loop=False)


def main():
    parser = argparse.ArgumentParser(description="Zilla Panchayat Data Extraction Pipeline")
    parser.add_argument("--loop", action="store_true", help="Continuously run pipeline in an auto-restart loop")
    parser.add_argument("--no-loop", action="store_true", help="Run only once without looping (override config)")
    parser.add_argument("--loop-delay", type=int, default=None, help="Cooldown seconds before next cycle starts")
    parser.add_argument("--reset-approved", action="store_true", help="Reset approved_action_plan_report flags now and exit")
    args = parser.parse_args()

    # Direct reset mode
    if args.reset_approved:
        reset_pipeline.reset_flags()
        return

    # Loop settings: command-line overrides config.py
    if args.loop:
        should_loop = True
    elif args.no_loop:
        should_loop = False
    else:
        should_loop = getattr(config, "AUTO_RESTART_LOOP", False)

    loop_delay = args.loop_delay if args.loop_delay is not None else getattr(config, "LOOP_DELAY_SECONDS", 10)
    max_cycles = getattr(config, "MAX_LOOP_ITERATIONS", None)
    auto_reset = getattr(config, "AUTO_RESET_APPROVED_ACTION", True)

    cycle = 1
    while True:
        run_pipeline_cycle(cycle=cycle, should_loop=should_loop)

        if not should_loop:
            break

        if max_cycles and cycle >= max_cycles:
            print(f"\n[LOOP] Reached maximum configured cycles ({max_cycles}). Exiting loop.")
            break

        # Reset approved_action_plan_report flags for the next cycle
        if auto_reset:
            print(f"\n[LOOP] Resetting approved_action_plan_report for next cycle...")
            reset_pipeline.reset_flags()

        print(f"\n[LOOP] Cycle #{cycle} completed.")
        print(f"[LOOP] Starting Cycle #{cycle + 1} automatically in {loop_delay} seconds...")
        print("[LOOP] Press Ctrl+C at any time to stop the automation loop cleanly.\n")

        try:
            for s in range(loop_delay, 0, -1):
                print(f"\r  Restarting Cycle #{cycle + 1} in {s}s... (Ctrl+C to stop) ", end="", flush=True)
                time.sleep(1)
            print(f"\r  Restarting Cycle #{cycle + 1} NOW!                                   \n")
        except KeyboardInterrupt:
            print("\n\n[STOP] Automation loop stopped by user during cooldown.")
            break

        cycle += 1


if __name__ == "__main__":
    global_start = time.time()
    try:
        main()
    except KeyboardInterrupt:
        print(f"\n\n[STOP] Zilla Panchayat Pipeline forcefully interrupted by user (Ctrl+C) after {time.time() - global_start:.2f} seconds! Exiting cleanly...")
        os._exit(0)

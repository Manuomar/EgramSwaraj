"""
run_export_pipeline.py
===================================================
Main pipeline runner for exporting data from MySQL DB.
Executes the database export and data processing steps.
"""

import time
import os
import sys

import config
import download_from_db


def run_pipeline():
    print("=" * 70)
    print("      DATABASE & CSV/EXCEL EXPORT PIPELINE         ")
    print(f"  Target DB: {config.DB_CONFIG['database']}")
    print(f"  Export Format: {config.EXPORT_FORMAT}")
    print(f"  District Filter: {config.DISTRICT_FILTER}")
    print(f"  Month Filter: {config.MONTH_FILTER}")
    print(f"  Start Date: {getattr(config, 'START_DATE', None)}")
    print(f"  End Date: {getattr(config, 'END_DATE', None)}")
    print("=" * 70)

    start_time = time.time()

    steps = [
        ("STEP 1: Exporting Tables from Database", lambda: download_from_db.main()),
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
            print("Pipeline aborted.")
            return

    end_time = time.time()
    total_time = end_time - start_time
    print("=" * 70)
    print(f"  EXPORT PIPELINE COMPLETED SUCCESSFULLY in {total_time:.2f} seconds!")
    print("=" * 70)


if __name__ == "__main__":
    start_time = time.time()
    try:
        run_pipeline()
    except KeyboardInterrupt:
        print(f"\n\n[STOP] Export Pipeline forcefully interrupted by user (Ctrl+C) after {time.time() - start_time:.2f} seconds! Exiting cleanly...")
        os._exit(0)

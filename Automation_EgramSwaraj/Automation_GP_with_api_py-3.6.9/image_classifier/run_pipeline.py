"""
python run_pipeline.py
===================================================
Main pipeline runner for Month-Wise Image Fetch & Process.
"""

import time
import os
import sys


def main():
    print("=" * 70)
    print("      MONTH-WISE IMAGE FETCH & CLASSIFICATION PIPELINE     ")
    print("=" * 70)
    
    start_time = time.time()

    print("\n" + "=" * 70)
    print("  >>> STARTING PIPELINE STEP 1: Verifying Database Setup")
    print("=" * 70 + "\n")
    s1 = time.time()
    ret_code = os.system(f'"{sys.executable}" migrate_database.py')
    if ret_code != 0:
        print("[ERROR] Database migration failed. Stopping pipeline.")
        return
    print("\n" + "=" * 70)
    print(f"  <<< COMPLETED PIPELINE STEP 1 (Elapsed: {time.time() - s1:.2f} seconds)")
    print("=" * 70 + "\n")

    print("\n" + "=" * 70)
    print("  >>> STARTING PIPELINE STEP 2: Continuous Month-Wise Image Processing")
    print("=" * 70 + "\n")
    s2 = time.time()
    ret_code = os.system(f'"{sys.executable}" fetch_and_classify_images.py')
    if ret_code != 0:
        print("\n[INFO] Pipeline execution stopped by user or due to an error.")
        return
    print("\n" + "=" * 70)
    print(f"  <<< COMPLETED PIPELINE STEP 2 (Elapsed: {time.time() - s2:.2f} seconds)")
    print("=" * 70 + "\n")

    total_time = time.time() - start_time
    print("=" * 70)
    print(f"  PIPELINE COMPLETED SUCCESSFULLY IN {total_time:.2f} SECONDS")
    print("=" * 70)


if __name__ == "__main__":
    global_start = time.time()
    try:
        main()
    except KeyboardInterrupt:
        print(f"\n\n[STOP] Pipeline forcefully interrupted by user (Ctrl+C) after {time.time() - global_start:.2f} seconds! Exiting cleanly...")
        os._exit(0)

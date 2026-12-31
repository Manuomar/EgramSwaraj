"""
reset_failures.py — Reset failed/skipped records in MySQL DB and local CSV files
==============================================================================

Database ke saare districts ke failures ek sath reset karne ke liye:

powershell
python reset_failures.py --all


Run:
    python reset_failures.py
    python reset_failures.py --month April --district Agra
    python reset_failures.py  --district prayagraj
"""

import os
import csv
import sys
import argparse
import mysql.connector
import config as cfg

def reset_db(month, district):
    print("[RESET] Connecting to database to reset failures...")
    try:
        conn = mysql.connector.connect(**cfg.DB_CONFIG)
        cursor = conn.cursor()
        
        # Check source table columns
        cursor.execute(f"SHOW COLUMNS FROM {cfg.SOURCE_TABLE}")
        source_cols = {row[0] for row in cursor.fetchall()}
        
        # Check destination table columns
        cursor.execute(f"SHOW COLUMNS FROM {cfg.DESTINATION_TABLE}")
        dest_cols = {row[0] for row in cursor.fetchall()}

        # 1. Reset destination table failed rows (where is_success = 0)
        # We delete these failed rows so they can be re-inserted cleanly during next import
        delete_dest_query = f"DELETE FROM {cfg.DESTINATION_TABLE} WHERE is_success = 0"
        delete_params = []

        if district and "district" in dest_cols:
            delete_dest_query += " AND district = %s"
            delete_params.append(district)

        cursor.execute(delete_dest_query, tuple(delete_params))
        deleted_rows = cursor.rowcount
        print(f"[RESET] Deleted {deleted_rows} failed rows (is_success = 0) from {cfg.DESTINATION_TABLE}.")

        # 2. Reset source table tracking status (set is_structured = 0 where is_structured = 2)
        update_source_query = f"UPDATE {cfg.SOURCE_TABLE} SET is_structured = 0 WHERE is_structured = 2"
        update_params = []

        if district and "district" in source_cols:
            update_source_query += " AND district = %s"
            update_params.append(district)

        cursor.execute(update_source_query, tuple(update_params))
        updated_rows = cursor.rowcount
        print(f"[RESET] Updated {updated_rows} rows in {cfg.SOURCE_TABLE} (is_structured reset from 2 to 0).")

        conn.commit()
        cursor.close()
        conn.close()
        print("[RESET] Database reset completed successfully.")
    except mysql.connector.Error as e:
        print(f"[ERROR] Database reset failed: {e}")
        print("        (Proceeding with CSV files reset...)")


def reset_csv_files(month, district):
    print("[RESET] Resetting CSV files...")
    
    # Locate files based on parameters or config
    month_val = month or (cfg.MONTH if hasattr(cfg, "MONTH") else None)
    dist_val = district or (cfg.DISTRICT if hasattr(cfg, "DISTRICT") else None)
    
    suffix = ""
    folder_prefix = ""
    if month_val and dist_val:
        month_cap = str(month_val).strip().capitalize()
        dist_cap = str(dist_val).strip().capitalize()
        month_low = str(month_val).strip().lower()
        dist_low = str(dist_val).strip().lower()
        suffix = f"_{month_low}_{dist_low}"
        folder_prefix = os.path.join(month_cap, dist_cap)

    # 1. Reset pending_images_{month}_{district}.csv (set 'is_structured' from 2 to 0)
    pending_csv = os.path.join(folder_prefix, f"pending_images{suffix}.csv")
    if not os.path.exists(pending_csv) and os.path.exists(f"pending_images{suffix}.csv"):
        pending_csv = f"pending_images{suffix}.csv"
        
    if os.path.isfile(pending_csv):
        print(f"[RESET] Resetting '{pending_csv}'...")
        temp_rows = []
        updated_count = 0
        with open(pending_csv, "r", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            fieldnames = reader.fieldnames
            for row in reader:
                if row.get("is_structured") == "2":
                    row["is_structured"] = "0"
                    updated_count += 1
                temp_rows.append(row)
        
        with open(pending_csv, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(temp_rows)
        print(f"[RESET] Reset {updated_count} rows in '{pending_csv}' (changed status 2 to 0).")
    else:
        print(f"[RESET] Info: Pending CSV '{pending_csv}' not found, skipping.")

    # 2. Reset progress_log_{month}_{district}.csv (remove rows with status 2)
    progress_log = os.path.join(folder_prefix, f"progress_log{suffix}.csv")
    if not os.path.exists(progress_log) and os.path.exists(f"progress_log{suffix}.csv"):
        progress_log = f"progress_log{suffix}.csv"
        
    if os.path.isfile(progress_log):
        print(f"[RESET] Removing failures from '{progress_log}'...")
        temp_rows = []
        removed_count = 0
        with open(progress_log, "r", newline="", encoding="utf-8") as f:
            reader = csv.reader(f)
            for row in reader:
                if len(row) >= 2 and row[1] == "2":
                    removed_count += 1
                else:
                    temp_rows.append(row)
                    
        with open(progress_log, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerows(temp_rows)
        print(f"[RESET] Removed {removed_count} failed entries from '{progress_log}'.")
    else:
        print(f"[RESET] Info: Progress log '{progress_log}' not found, skipping.")


def main():
    parser = argparse.ArgumentParser(description="Reset failed structures (status 2 and is_success = 0)")
    parser.add_argument("--month", default=None, help="Month name (e.g. April)")
    parser.add_argument("--district", default=None, help="District name (e.g. Agra)")
    args = parser.parse_args()

    # Load defaults from config if not specified
    month_val = args.month or (cfg.MONTH if hasattr(cfg, "MONTH") else None)
    dist_val = args.district or (cfg.DISTRICT if hasattr(cfg, "DISTRICT") else None)

    print("======================================================================")
    print("                 EXTRACTION FAILURES RESET SCRIPT")
    print("======================================================================")
    print(f"[CONFIG] Month   : {month_val}")
    print(f"[CONFIG] District: {dist_val}")
    print("-" * 70)

    # 1. Reset Database Table
    reset_db(month_val, dist_val)
    
    # 2. Reset CSV files
    reset_csv_files(month_val, dist_val)
    
    print("\n[SUCCESS] Reset complete! Failed items can now be extracted/imported again.")


if __name__ == "__main__":
    main()

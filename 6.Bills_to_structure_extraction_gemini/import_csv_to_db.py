"""
import_csv_to_db.py — LAPTOP PAR CHALAO (Colab se CSV download karne ke baad)
================================================================
Colab se aayi `structured_results.csv` aur `structured_results_items.csv`
ko local MySQL me `structured_data_results` / `structured_data_items`
table me daalti hai, aur source table (image_classification_results) me
is_structured = 1 (ya 2 agar download fail hua tha) set karti hai.

Run:
    python import_csv_to_db.py --main structured_results.csv --items structured_results_items.csv
"""

import argparse
import csv
import json
import os
import sys
import mysql.connector
import config as cfg


def ensure_tables(cursor, sample_fields):
    """Reuses same schema as structure_extractor.py's setup_database_schema (simplified)."""
    cursor.execute(f"""
        ALTER TABLE {cfg.SOURCE_TABLE} ADD COLUMN is_structured INT DEFAULT 0
    """) if not _column_exists(cursor, cfg.SOURCE_TABLE, "is_structured") else None

    cursor.execute(f"""
        CREATE TABLE IF NOT EXISTS {cfg.DESTINATION_TABLE} (
            sno INT AUTO_INCREMENT PRIMARY KEY,
            district VARCHAR(100) NULL,
            voucher_sno INT NOT NULL,
            image_classification_sno INT NOT NULL,
            file_url TEXT NOT NULL,
            classification VARCHAR(100),
            is_success TINYINT DEFAULT 1,
            status_code INT NULL,
            error_msg TEXT NULL,
            extracted_json LONGTEXT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uq_classification_sno (image_classification_sno)
        )
    """)

    # Alter destination table to add district if not present
    if not _column_exists(cursor, cfg.DESTINATION_TABLE, "district"):
        print("[SCHEMA] Adding 'district' column to destination table...")
        cursor.execute(f"ALTER TABLE {cfg.DESTINATION_TABLE} ADD COLUMN district VARCHAR(100) NULL")
        # Run one-time migration to populate district for existing records
        print("[SCHEMA] Running one-time migration to update district for existing records...")
        cursor.execute(f"""
            UPDATE {cfg.DESTINATION_TABLE} d
            JOIN {cfg.SOURCE_TABLE} r ON d.image_classification_sno = r.sno
            SET d.district = r.district
            WHERE d.district IS NULL
        """)

    for field in cfg.FIELDS_TO_EXTRACT:
        if not _column_exists(cursor, cfg.DESTINATION_TABLE, field):
            cursor.execute(f"ALTER TABLE {cfg.DESTINATION_TABLE} ADD COLUMN {field} LONGTEXT NULL")

    items_table = getattr(cfg, "ITEMS_DESTINATION_TABLE", "structured_data_items")
    cursor.execute(f"""
        CREATE TABLE IF NOT EXISTS {items_table} (
            sno INT AUTO_INCREMENT PRIMARY KEY,
            structured_data_sno INT NOT NULL,
            voucher_sno INT NOT NULL,
            image_classification_sno INT NOT NULL,
            item_name TEXT NULL,
            quantity VARCHAR(100) NULL,
            rate VARCHAR(100) NULL,
            amount VARCHAR(100) NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_structured_sno (structured_data_sno),
            INDEX idx_class_sno (image_classification_sno)
        )
    """)


def _column_exists(cursor, table, column):
    cursor.execute(f"SHOW COLUMNS FROM {table} LIKE %s", (column,))
    return cursor.fetchone() is not None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--main", default=None, help="Path to the main structured results CSV")
    parser.add_argument("--items", default=None, help="Path to the items breakdown CSV")
    parser.add_argument("--month", default=None, help="Month to locate CSV files (e.g. April)")
    parser.add_argument("--district", default=None, help="District to locate CSV files (e.g. Agra)")
    args = parser.parse_args()

    # Determine files to load
    main_file = args.main
    items_file = args.items

    if not main_file:
        # 1. If month and district are passed via command-line arguments, prioritize them
        if args.month and args.district:
            dist = args.district[0] if isinstance(args.district, list) else args.district
            month_cap = str(args.month).strip().capitalize()
            dist_cap = str(dist).strip().capitalize()
            month_low = str(args.month).strip().lower()
            dist_low = str(dist).strip().lower()

            main_file = os.path.join(month_cap, dist_cap, f"structured_results_{month_low}_{dist_low}.csv")
            items_file = os.path.join(month_cap, dist_cap, f"structured_results_items_{month_low}_{dist_low}.csv")
        # 2. Check if config.py has manual structured results defined and the file exists
        elif hasattr(cfg, "MANUAL_STRUCTURED_RESULTS_CSV") and cfg.MANUAL_STRUCTURED_RESULTS_CSV and os.path.isfile(cfg.MANUAL_STRUCTURED_RESULTS_CSV):
            main_file = cfg.MANUAL_STRUCTURED_RESULTS_CSV
            items_file = getattr(cfg, "MANUAL_STRUCTURED_RESULTS_ITEMS_CSV", None)
        # 3. Check if config.py has structured results path defined
        elif hasattr(cfg, "STRUCTURED_RESULTS_CSV") and cfg.STRUCTURED_RESULTS_CSV:
            main_file = cfg.STRUCTURED_RESULTS_CSV
            items_file = cfg.STRUCTURED_RESULTS_ITEMS_CSV
        # 4. Fallback to defaults
        else:
            main_file = "structured_results.csv"
            items_file = "structured_results_items.csv"

    if not os.path.isfile(main_file):
        print(f"[ERROR] Main CSV file '{main_file}' not found!")
        print("   Please make sure the file exists or specify --main, or check config.py configuration.")
        sys.exit(1)

    print(f"[IMPORT] Using main file : {main_file}")
    print(f"[IMPORT] Using items file: {items_file if (items_file and os.path.isfile(items_file)) else 'None (Skipping items)'}")

    conn = mysql.connector.connect(**cfg.DB_CONFIG)
    cursor = conn.cursor()
    ensure_tables(cursor, cfg.FIELDS_TO_EXTRACT)
    conn.commit()

    items_table = getattr(cfg, "ITEMS_DESTINATION_TABLE", "structured_data_items")
    extract_fields = [f for f in cfg.FIELDS_TO_EXTRACT if f != "items"]

    insert_main_cols = (
        ["voucher_sno", "image_classification_sno", "file_url", "classification",
         "is_success", "status_code", "error_msg", "extracted_json", "district"] + extract_fields
    )
    update_parts = [f"{col} = VALUES({col})" for col in insert_main_cols if col != "image_classification_sno"]
    insert_main_query = f"""
        INSERT INTO {cfg.DESTINATION_TABLE} ({', '.join(insert_main_cols)})
        VALUES ({', '.join(['%s'] * len(insert_main_cols))})
        ON DUPLICATE KEY UPDATE {', '.join(update_parts)}
    """
    update_tracking_query = f"UPDATE {cfg.SOURCE_TABLE} SET is_structured = %s WHERE sno = %s"

    main_count = 0
    tracking_batch = []
    class_sno_to_main_sno = {}

    # Pre-fetch district values from SOURCE_TABLE for all snos in the CSV file
    sno_to_district = {}
    sno_list = []
    try:
        with open(main_file, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                sno_list.append(row["image_classification_sno"])
    except Exception as e:
        print(f"[ERROR] Reading sno list from CSV failed: {e}")
        sys.exit(1)

    if sno_list:
        print(f"[IMPORT] Pre-fetching district mapping for {len(sno_list)} records from database...")
        for i in range(0, len(sno_list), 5000):
            chunk = sno_list[i:i+5000]
            placeholders = ", ".join(["%s"] * len(chunk))
            cursor.execute(f"SELECT sno, district FROM {cfg.SOURCE_TABLE} WHERE sno IN ({placeholders})", tuple(chunk))
            for r in cursor.fetchall():
                sno_to_district[str(r[0])] = r[1]

    with open(main_file, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if "is_success" not in row:
                is_success = 1
            else:
                is_success_val = row.get("is_success")
                if is_success_val in ("1", 1, "True", "true", "TRUE", "") or is_success_val is None:
                    is_success = 1
                else:
                    is_success = 0
            items_json = row.get("items_json") or None
            dist_val = sno_to_district.get(str(row["image_classification_sno"]))
            values = [
                row["voucher_sno"], row["image_classification_sno"], row["file_url"],
                row.get("classification", ""), is_success,
                row.get("status_code") or None, row.get("error_msg") or None,
                items_json, dist_val,
            ] + [row.get(f) or None for f in extract_fields]

            cursor.execute(insert_main_query, tuple(values))
            
            # Fetch the main structured_data_results sno (auto-increment PRIMARY KEY)
            cursor.execute(
                f"SELECT sno FROM {cfg.DESTINATION_TABLE} WHERE image_classification_sno = %s",
                (row["image_classification_sno"],)
            )
            r = cursor.fetchone()
            main_sno = r[0] if r else None

            # Delete any existing item breakdown for this image classification record to avoid duplicates when re-importing
            cursor.execute(
                f"DELETE FROM {items_table} WHERE image_classification_sno = %s",
                (row["image_classification_sno"],)
            )

            class_sno_to_main_sno[row["image_classification_sno"]] = main_sno
            tracking_status = 1 if is_success else 2
            tracking_batch.append((tracking_status, row["image_classification_sno"]))
            main_count += 1

            if main_count % 200 == 0:
                cursor.executemany(update_tracking_query, tracking_batch)
                conn.commit()
                tracking_batch = []
                print(f"[IMPORT] {main_count} main rows imported...")

    if tracking_batch:
        cursor.executemany(update_tracking_query, tracking_batch)
        conn.commit()

    print(f"[IMPORT] Total main rows imported: {main_count}")

    items_count = 0
    if items_file and os.path.isfile(items_file):
        items_insert_query = f"""
            INSERT INTO {items_table}
            (structured_data_sno, voucher_sno, image_classification_sno, item_name, quantity, rate, amount)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """
        batch = []
        with open(items_file, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                main_sno = class_sno_to_main_sno.get(row["image_classification_sno"])
                if not main_sno:
                    continue
                batch.append((
                    main_sno, row["voucher_sno"], row["image_classification_sno"],
                    row.get("item_name", ""), row.get("quantity") or None,
                    row.get("rate") or None, row.get("amount") or None,
                ))
                if len(batch) >= 200:
                    cursor.executemany(items_insert_query, batch)
                    conn.commit()
                    items_count += len(batch)
                    batch = []
        if batch:
            cursor.executemany(items_insert_query, batch)
            conn.commit()
            items_count += len(batch)

    print(f"[IMPORT] Total item rows imported: {items_count}")

    # Fetch and print per-district progress summary
    print("\n" + "="*80)
    print("                      PER-DISTRICT STATUS SUMMARY")
    print("="*80)
    print(f"{'District':<25} | {'Completed':<10} | {'Failed':<10} | {'Pending':<10} | {'Total':<10}")
    print("-"*80)
    try:
        placeholders = ", ".join(["LOWER(%s)"] * len(cfg.CLASSIFICATION_FILTER))
        query = f"""
            SELECT district, 
                   SUM(CASE WHEN is_structured = 1 THEN 1 ELSE 0 END) as done,
                   SUM(CASE WHEN is_structured = 2 THEN 1 ELSE 0 END) as failed,
                   SUM(CASE WHEN is_structured = 0 OR is_structured IS NULL THEN 1 ELSE 0 END) as pending,
                   COUNT(*) as total
            FROM {cfg.SOURCE_TABLE}
            WHERE LOWER(classification) IN ({placeholders})
            GROUP BY district
            ORDER BY done DESC, district ASC
        """
        params = [c.lower() for c in cfg.CLASSIFICATION_FILTER]
        cursor.execute(query, tuple(params))
        for row in cursor.fetchall():
            dist_name = row[0] or "Unknown"
            print(f"{dist_name:<25} | {row[1]:<10} | {row[2]:<10} | {row[3]:<10} | {row[4]:<10}")
    except Exception as e:
        print(f"[SUMMARY_ERROR] Could not fetch district summary: {e}")
    print("="*80 + "\n")

    cursor.close()
    conn.close()
    print("[DONE] Database update complete.")


if __name__ == "__main__":
    main()

"""
export_pending_to_csv.py — LAPTOP PAR CHALAO
================================================================
Yeh script aapke local MySQL se un images ko CSV me export karti hai
jo abhi tak structure nahi hui hain (is_structured = 0/NULL), aur jo
config.py ke CLASSIFICATION_FILTER / DISTRICT filter se match karti hain.

Is CSV ko phir Google Colab par upload karke `structure_extractor_colab.py`
chalao — Colab ko DB se koi connection nahi chahiye.

Run:
    python export_pending_to_csv.py

    python import_csv_to_db.py --main batch_results/structured_results_gemini_pending_images_prayag.csv --items batch_results/structured_results_items_gemini_pending_images_prayag.csv

Output:
    pending_images.csv  (usi folder me jaha yeh script hai)
"""

import csv
import os
import sys
import argparse
import mysql.connector
import config as cfg

OUTPUT_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pending_images.csv")


def main():
    global OUTPUT_CSV
    parser = argparse.ArgumentParser(description="Export pending records to CSV")
    parser.add_argument("--output", "-o", default=None, help="Output CSV filename")
    args = parser.parse_args()

    default_filename = "pending_images.csv"
    if hasattr(cfg, "MONTH") and cfg.MONTH:
        if isinstance(cfg.MONTH, str):
            default_filename = f"pending_images_{cfg.MONTH.lower()}.csv"
        elif isinstance(cfg.MONTH, list) and len(cfg.MONTH) == 1:
            default_filename = f"pending_images_{cfg.MONTH[0].lower()}.csv"

    if args.output:
        if os.path.isabs(args.output):
            OUTPUT_CSV = args.output
        else:
            OUTPUT_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), args.output)
    else:
        OUTPUT_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), default_filename)

    conn = mysql.connector.connect(**cfg.DB_CONFIG)
    cursor = conn.cursor(dictionary=True)

    # Detect available metadata columns dynamically (same logic as structure_extractor.py)
    cursor.execute(f"SHOW COLUMNS FROM {cfg.SOURCE_TABLE}")
    source_cols = {r["Field"] for r in cursor.fetchall()}
    metadata_cols_to_sync = ["district", "block", "village", "village_code", "confidence"]
    active_metadata_cols = [c for c in metadata_cols_to_sync if c in source_cols]

    # Resolve voucher table name from config
    voucher_table = getattr(cfg, "VOUCHER_TABLE", "voucher_wise_summary_report")

    # Select fields list (prefixed with table alias 'r' and 'v')
    select_cols_list = (
        ["r.sno", "r.voucher_sno", "r.file_url", "r.classification"] 
        + [f"r.{c}" for c in active_metadata_cols]
        + ["v.month AS month"]
    )
    select_fields = ["sno", "voucher_sno", "file_url", "classification"] + active_metadata_cols + ["month"]

    # is_structured ko bhi select karo (yeh column DB me already hai) — CSV me
    # dikhega taaki source DB ke sath consistent rahe. Query already sirf 0/NULL
    # wale rows fetch karti hai, isliye yeh hamesha 0 aayega, is_structured tracking
    # Colab script khud is CSV me update karegi.
    select_fields_str = ", ".join(select_cols_list) + ", COALESCE(r.is_structured, 0) AS is_structured"

    placeholders = ", ".join(["LOWER(%s)"] * len(cfg.CLASSIFICATION_FILTER))
    query = f"""
        SELECT {select_fields_str}
        FROM {cfg.SOURCE_TABLE} r
        LEFT JOIN {voucher_table} v ON r.voucher_sno = v.sno
        WHERE (r.is_structured IS NULL OR r.is_structured = 0)
          AND LOWER(r.classification) IN ({placeholders})
    """
    params = [c.lower() for c in cfg.CLASSIFICATION_FILTER]

    if cfg.DISTRICT and "district" in source_cols:
        if isinstance(cfg.DISTRICT, list):
            dist_ph = ", ".join(["LOWER(%s)"] * len(cfg.DISTRICT))
            query += f" AND LOWER(r.district) IN ({dist_ph})"
            params.extend([d.lower() for d in cfg.DISTRICT])
        else:
            query += " AND LOWER(r.district) = LOWER(%s)"
            params.append(cfg.DISTRICT)

    if hasattr(cfg, "MONTH") and cfg.MONTH:
        if isinstance(cfg.MONTH, list):
            month_ph = ", ".join(["LOWER(%s)"] * len(cfg.MONTH))
            query += f" AND LOWER(v.month) IN ({month_ph})"
            params.extend([m.lower() for m in cfg.MONTH])
        else:
            query += " AND LOWER(v.month) = LOWER(%s)"
            params.append(cfg.MONTH)

    # Build filter info print string
    filter_info = f"Classification: {cfg.CLASSIFICATION_FILTER}"
    if cfg.DISTRICT:
        filter_info += f" | District: {cfg.DISTRICT}"
    if hasattr(cfg, "MONTH") and cfg.MONTH:
        filter_info += f" | Month: {cfg.MONTH}"
    print(f"[EXPORT] Fetching pending records matching {filter_info} ...")
    cursor.execute(query, tuple(params))
    rows = cursor.fetchall()
    cursor.close()
    conn.close()

    if not rows:
        print("[EXPORT] Koi pending record nahi mila. Kuch export nahi hua.")
        sys.exit(0)

    with open(OUTPUT_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=select_fields + ["is_structured"])
        writer.writeheader()
        writer.writerows(rows)

    print(f"[EXPORT] {len(rows)} records CSV me likhe gaye: {OUTPUT_CSV}")
    print("[EXPORT] Ab is CSV ko Google Colab par upload karo (ya Google Drive ke through).")


if __name__ == "__main__":
    main()
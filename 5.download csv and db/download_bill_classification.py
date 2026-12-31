"""
download_bill_image.py
===================================================
Exports records with classification = 'Bill' from the image table to a CSV file.
Supports database connectivity and district filtering.
"""

import os
import sys
import csv
from datetime import datetime
import mysql.connector

# Import config.py from the current folder
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import config
except ImportError:
    print("[ERROR] config.py not found in the current directory.")
    sys.exit(1)

DB_CONFIG = config.DB_CONFIG
DISTRICT_FILTER = getattr(config, "DISTRICT_FILTER", None)

def main():
    print("=" * 70)
    print("      EXPORT BILLS CSV FROM IMAGE CLASSIFICATION TABLE     ")
    print("=" * 70)
    print(f"Target DB: {DB_CONFIG['database']}")
    
    try:
        conn = mysql.connector.connect(**DB_CONFIG)
        cursor = conn.cursor()
    except Exception as e:
        print(f"❌ Database connection failed: {e}")
        return

    # Check table existence
    cursor.execute("SHOW TABLES LIKE 'image_classification_results'")
    if not cursor.fetchone():
        print("❌ Error: Table 'image_classification_results' does not exist in the database.")
        cursor.close()
        conn.close()
        return

    # Get column names
    cursor.execute("SHOW COLUMNS FROM image_classification_results")
    columns = [row[0] if isinstance(row, tuple) else row["Field"] for row in cursor.fetchall()]
    
    # Base query
    query = "SELECT * FROM image_classification_results WHERE LOWER(classification) = 'bill'"
    params = []
    
    # District filter
    if DISTRICT_FILTER:
        districts = [DISTRICT_FILTER] if isinstance(DISTRICT_FILTER, str) else list(DISTRICT_FILTER)
        placeholders = ", ".join(["%s"] * len(districts))
        query += f" AND district IN ({placeholders})"
        params.extend(districts)
        print(f"Applying District Filter: {districts}")

    try:
        print("Fetching data from MySQL database...")
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
    except Exception as e:
        print(f"❌ Failed to fetch data: {e}")
        cursor.close()
        conn.close()
        return

    total_rows = len(rows)
    print(f"Found {total_rows:,} records with classification 'Bill'.")
    
    if total_rows == 0:
        print("No data to export.")
        cursor.close()
        conn.close()
        return

    # CSV File name
    district_suffix = "All_Districts"
    if DISTRICT_FILTER:
        if isinstance(DISTRICT_FILTER, str):
            district_suffix = DISTRICT_FILTER.replace(" ", "_")
        else:
            district_suffix = f"Selected_{len(DISTRICT_FILTER)}_Districts"
            
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_filename = f"image_classification_results_bills_{district_suffix}_{timestamp}.csv"
    
    try:
        print(f"Writing to CSV file: {csv_filename}...")
        with open(csv_filename, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(columns)
            writer.writerows(rows)
        print(f"\n✅ [SUCCESS] CSV Saved: {csv_filename} ({total_rows:,} rows)")
    except Exception as e:
        print(f"❌ Failed to write CSV file: {e}")
        
    cursor.close()
    conn.close()
    print("=" * 70)

if __name__ == "__main__":
    main()

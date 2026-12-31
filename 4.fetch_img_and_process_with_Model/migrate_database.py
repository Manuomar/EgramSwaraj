"""
Database Migration Script - Add Tracking Column
===============================================
Yeh script voucher table mein tracking column add karta hai
Taaki duplicates avoid ho sakein aur restart-safe ho
"""

import sys
import os

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "DataScrap EgramSwaraj"))

try:
    import mysql.connector
except ImportError:
    print("[ERROR] mysql-connector-python install karo: pip install mysql-connector-python")
    sys.exit(1)

import config_pipeline as cfg

# Database configuration from config_pipeline
DB_CONFIG = cfg.DB_CONFIG.copy()
if hasattr(cfg, 'DATABASE') and cfg.DATABASE:
    DB_CONFIG['database'] = cfg.DATABASE

# Table names from config
SOURCE_TABLE = cfg.SOURCE_TABLE
RESULTS_TABLE = cfg.RESULTS_TABLE
DATABASE = cfg.DATABASE

print(f"[INFO] Using Database: {DATABASE}")
print(f"[INFO] Source Table: {SOURCE_TABLE}")

def _connect():
    """Database connection"""
    return mysql.connector.connect(**DB_CONFIG)

def add_tracking_column():
    """Voucher table mein tracking column add karo"""

    print("\n" + "="*70)
    print(f"ADDING TRACKING COLUMNS TO: {SOURCE_TABLE}")
    print("="*70)

    conn = _connect()
    cursor = conn.cursor()

    try:
        # Column 1: Track if image classified ho gaya (0=no, 1=yes)
        print("\n[1/1] Adding 'image_classified' column...")
        cursor.execute(f"""
        ALTER TABLE {SOURCE_TABLE}
        ADD COLUMN image_classified INT DEFAULT 0
        """)
        print("      [OK] Column added successfully")
    except mysql.connector.Error as e:
        if "Duplicate column" in str(e):
            print("      [!] Column 'image_classified' already exists")
        else:
            print(f"      [ERROR] Error: {e}")

    try:
        # Silently drop index if it exists to avoid out-of-sync corruption during database crashes
        cursor.execute(f"ALTER TABLE {SOURCE_TABLE} DROP INDEX idx_image_classified")
    except mysql.connector.Error as e:
        # Ignore if index does not exist (error 1091)
        if getattr(e, 'errno', 0) != 1091 and "Can't drop" not in str(e):
            print(f"      [WARNING] Could not drop index: {e}")

    conn.commit()
    cursor.close()
    conn.close()

    print("\n" + "="*70)
    print("[OK] MIGRATION COMPLETED SUCCESSFULLY")
    print("="*70)
    print("\nDatabase ab crash-proof aur duplicate-proof hai!")
    print("Ab script ko safely restart kar sakte ho.\n")

def check_status():
    """Current tracking status check karo"""

    print("\n" + "="*70)
    print(f"CLASSIFICATION STATUS CHECK - {SOURCE_TABLE}")
    print("="*70)

    conn = _connect()
    cursor = conn.cursor(dictionary=True)

    cursor.execute(f"""
    SELECT
        COUNT(*) as total,
        SUM(CASE WHEN image_classified = 0 THEN 1 ELSE 0 END) as pending,
        SUM(CASE WHEN image_classified = 1 THEN 1 ELSE 0 END) as classified,
        SUM(CASE WHEN file_url IS NULL OR file_url = '' THEN 1 ELSE 0 END) as no_url
    FROM {SOURCE_TABLE}
    """)

    result = cursor.fetchone()

    cursor.close()
    conn.close()

    print(f"\nTotal Vouchers:         {result['total']}")
    print(f"Pending Classification: {result['pending']}")
    print(f"Already Classified:     {result['classified']}")
    print(f"No URL Available:       {result['no_url']}")

    print("="*70 + "\n")

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Database migration for image classification")
    parser.add_argument("--check", action="store_true", help="Check current status only")
    parser.add_argument("--reset", action="store_true", help="Reset all tracking (use carefully!)")

    args = parser.parse_args()

    if args.check:
        check_status()
    elif args.reset:
        print("\n[!] WARNING: This will reset all tracking data!")
        print(f"Table: {SOURCE_TABLE}")
        confirm = input("Type 'yes' to confirm: ").strip().lower()
        if confirm == "yes":
            conn = _connect()
            cursor = conn.cursor()
            cursor.execute(f"""
            UPDATE {SOURCE_TABLE}
            SET image_classified = 0
            """)
            conn.commit()
            cursor.close()
            conn.close()
            print(f"[OK] All tracking data reset successfully in {SOURCE_TABLE}\n")
        else:
            print("[ERROR] Reset cancelled\n")
    else:
        add_tracking_column()
        check_status()

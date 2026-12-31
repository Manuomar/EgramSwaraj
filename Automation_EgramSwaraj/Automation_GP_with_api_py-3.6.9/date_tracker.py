"""
date_tracker.py — Date-wise Tracking for approved_action_plan_report
====================================================================
Yeh module approved_action_plan_report table me date-wise tracking
add karta hai:

  - voucher_fetched_date DATETIME   -> jab voucher fetch hua
  - photo_fetched_date   DATETIME   -> jab photo data fetch hua

Functions:
  - ensure_date_columns()  -> columns add karo agar exist nahi karti
  - get_daily_progress()   -> ek din ka progress dikhao
  - get_progress_summary() -> poora progress summary with date breakdown
  - print_status_report()  -> pretty-print DB status for all tables
"""

import mysql.connector
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import master_config as cfg


def _connect():
    return mysql.connector.connect(**cfg.DB_CONFIG)


def ensure_date_columns():
    """Add date tracking columns to approved_action_plan_report if they don't exist."""
    conn = _connect()
    cursor = conn.cursor()

    # Check if table exists
    cursor.execute("SHOW TABLES LIKE 'approved_action_plan_report'")
    if not cursor.fetchone():
        print("[DATE_TRACKER] Table 'approved_action_plan_report' does not exist yet. Columns will be added when scraper runs.")
        cursor.close()
        conn.close()
        return

    # Check and add voucher_fetched_date
    cursor.execute("SHOW COLUMNS FROM approved_action_plan_report LIKE 'voucher_fetched_date'")
    if not cursor.fetchone():
        print("[DATE_TRACKER] Adding 'voucher_fetched_date' column...")
        cursor.execute(
            "ALTER TABLE approved_action_plan_report "
            "ADD COLUMN voucher_fetched_date DATETIME NULL"
        )
        # Backfill: existing get_voucher_details=1 rows get current timestamp
        cursor.execute(
            "UPDATE approved_action_plan_report "
            "SET voucher_fetched_date = NOW() "
            "WHERE get_voucher_details = 1 AND voucher_fetched_date IS NULL"
        )
        updated = cursor.rowcount
        print(f"[DATE_TRACKER] Backfilled {updated} existing rows with current timestamp.")
    else:
        print("[DATE_TRACKER] 'voucher_fetched_date' column already exists.")

    # Check and add photo_fetched_date
    cursor.execute("SHOW COLUMNS FROM approved_action_plan_report LIKE 'photo_fetched_date'")
    if not cursor.fetchone():
        print("[DATE_TRACKER] Adding 'photo_fetched_date' column...")
        cursor.execute(
            "ALTER TABLE approved_action_plan_report "
            "ADD COLUMN photo_fetched_date DATETIME NULL"
        )
        cursor.execute(
            "UPDATE approved_action_plan_report "
            "SET photo_fetched_date = NOW() "
            "WHERE get_photo_uploaded = 1 AND photo_fetched_date IS NULL"
        )
        updated = cursor.rowcount
        print(f"[DATE_TRACKER] Backfilled {updated} existing photo rows.")
    else:
        print("[DATE_TRACKER] 'photo_fetched_date' column already exists.")

    # Check and add expenditure_fetched_date on voucher_wise_summary_report
    cursor.execute("SHOW TABLES LIKE 'voucher_wise_summary_report'")
    if cursor.fetchone():
        cursor.execute("SHOW COLUMNS FROM voucher_wise_summary_report LIKE 'expenditure_fetched_date'")
        if not cursor.fetchone():
            print("[DATE_TRACKER] Adding 'expenditure_fetched_date' column to voucher_wise_summary_report...")
            cursor.execute(
                "ALTER TABLE voucher_wise_summary_report "
                "ADD COLUMN expenditure_fetched_date DATETIME NULL"
            )
            cursor.execute(
                "UPDATE voucher_wise_summary_report "
                "SET expenditure_fetched_date = NOW() "
                "WHERE expenditure_details_fetched = 1 AND expenditure_fetched_date IS NULL"
            )
            updated = cursor.rowcount
            print(f"[DATE_TRACKER] Backfilled {updated} existing expenditure rows.")
        else:
            print("[DATE_TRACKER] 'expenditure_fetched_date' column already exists.")

    conn.commit()
    cursor.close()
    conn.close()
    print("[DATE_TRACKER] Date columns ready.")


def get_daily_progress(date_str=None):
    """
    Returns daily progress for a given date (or today).
    date_str: 'YYYY-MM-DD' format, or None for today.
    """
    conn = _connect()
    cursor = conn.cursor(dictionary=True)

    if date_str is None:
        date_filter = "DATE(voucher_fetched_date) = CURDATE()"
        params = ()
    else:
        date_filter = "DATE(voucher_fetched_date) = %s"
        params = (date_str,)

    cursor.execute(f"""
        SELECT 
            district,
            COUNT(DISTINCT village_code) as villages_fetched
        FROM approved_action_plan_report
        WHERE {date_filter}
        GROUP BY district
        ORDER BY villages_fetched DESC
    """, params)

    results = cursor.fetchall()
    cursor.close()
    conn.close()
    return results


def get_progress_summary():
    """Returns overall progress with date breakdown."""
    conn = _connect()
    cursor = conn.cursor(dictionary=True)

    # Overall stats
    cursor.execute("""
        SELECT 
            COUNT(DISTINCT village_code) as total_villages,
            COUNT(DISTINCT CASE WHEN get_voucher_details = 1 THEN village_code END) as voucher_done,
            COUNT(DISTINCT CASE WHEN get_voucher_details = 0 THEN village_code END) as voucher_pending,
            COUNT(DISTINCT CASE WHEN get_photo_uploaded = 1 THEN village_code END) as photo_done,
            COUNT(DISTINCT CASE WHEN get_photo_uploaded = 0 THEN village_code END) as photo_pending
        FROM approved_action_plan_report
    """)
    overall = cursor.fetchone()

    # Date-wise breakdown (last 7 days)
    cursor.execute("""
        SELECT 
            DATE(voucher_fetched_date) as fetch_date,
            COUNT(DISTINCT village_code) as villages_fetched
        FROM approved_action_plan_report
        WHERE voucher_fetched_date IS NOT NULL
        GROUP BY DATE(voucher_fetched_date)
        ORDER BY fetch_date DESC
        LIMIT 7
    """)
    daily = cursor.fetchall()

    cursor.close()
    conn.close()
    return overall, daily


def _table_exists(cursor, table_name):
    """Check if a table exists in the database."""
    cursor.execute("SHOW TABLES LIKE %s", (table_name,))
    return cursor.fetchone() is not None


def _table_count(cursor, table_name):
    """Get row count for a table."""
    cursor.execute(f"SELECT COUNT(*) FROM {table_name}")
    return cursor.fetchone()[0]


def print_status_report():
    """Pretty-print full DB status report for all tables."""
    conn = _connect()
    cursor = conn.cursor()

    print("\n" + "=" * 80)
    print("              EGRAMSWARAJ DATABASE STATUS REPORT")
    print(f"              Database: {cfg.DB_CONFIG['database']}")
    print("=" * 80)

    tables = [
        "approved_action_plan_report",
        "voucher_wise_summary_report",
        "voucher_wise_summary_report_payment",
        "view_activity_details_activity_details",
        "view_activity_details_fund_allocation",
        "view_activity_details_technical_approval_details",
        "view_activity_details_administrative_approval_details",
        "view_activity_details_physical_progress_details",
        "view_activity_details_expenditure_details",
        "image_classification_results",
        "structured_data_results",
        "structured_data_items",
        "m_actionsoft_photo_uploaded_report",
    ]

    print(f"\n{'Table':<45} | {'Rows':>12}")
    print("-" * 62)
    for table in tables:
        if _table_exists(cursor, table):
            count = _table_count(cursor, table)
            print(f"{table:<45} | {count:>12,}")
        else:
            print(f"{table:<45} | {'NOT FOUND':>12}")

    # Approved Action Plan progress
    if _table_exists(cursor, "approved_action_plan_report"):
        print("\n" + "-" * 80)
        print("  APPROVED ACTION PLAN — VILLAGE FETCH PROGRESS")
        print("  (Village-wise status of Voucher and Photo scrapers)")
        print("-" * 80)
        cursor.execute("""
            SELECT 
                district,
                COUNT(DISTINCT village_code) as total,
                COUNT(DISTINCT CASE WHEN get_voucher_details = 1 THEN village_code END) as voucher_done,
                COUNT(DISTINCT CASE WHEN get_photo_uploaded = 1 THEN village_code END) as photo_done
            FROM approved_action_plan_report
            GROUP BY district
            ORDER BY district
        """)
        rows = cursor.fetchall()
        print(f"{'District':<25} | {'Total':>8} | {'Voucher Done':>12} | {'Photo Done':>12} | {'Voucher Pending':>15}")
        print("-" * 85)
        for row in rows:
            dist, total, v_done, p_done = row
            v_pending = total - v_done
            print(f"{(dist or 'Unknown'):<25} | {total:>8,} | {v_done:>12,} | {p_done:>12,} | {v_pending:>15,}")

    # Date-wise tracking
    cursor2 = conn.cursor(dictionary=True)
    cursor2.execute("SHOW COLUMNS FROM approved_action_plan_report LIKE 'voucher_fetched_date'")
    if cursor2.fetchone():
        print("\n" + "-" * 80)
        print("  DATE-WISE VOUCHER FETCH PROGRESS (Last 7 days)")
        print("  (Number of villages scraped per day)")
        print("-" * 80)
        cursor2.execute("""
            SELECT 
                DATE(voucher_fetched_date) as fetch_date,
                COUNT(DISTINCT village_code) as villages_fetched
            FROM approved_action_plan_report
            WHERE voucher_fetched_date IS NOT NULL
            GROUP BY DATE(voucher_fetched_date)
            ORDER BY fetch_date DESC
            LIMIT 7
        """)
        date_rows = cursor2.fetchall()
        if date_rows:
            print(f"{'Date':<20} | {'Villages Fetched':>18}")
            print("-" * 42)
            for dr in date_rows:
                print(f"{str(dr['fetch_date']):<20} | {dr['villages_fetched']:>18,}")
        else:
            print("  No date tracking data yet.")
    cursor2.close()

    # Image classification progress
    if _table_exists(cursor, "image_classification_results"):
        print("\n" + "-" * 80)
        print("  IMAGE CLASSIFICATION PROGRESS")
        print("  (Voucher image predictions: Bills vs Other images)")
        print("-" * 80)
        cursor.execute("""
            SELECT 
                district,
                COUNT(*) as total,
                SUM(CASE WHEN classification = 'Bill' THEN 1 ELSE 0 END) as bills,
                SUM(CASE WHEN classification != 'Bill' OR classification IS NULL THEN 1 ELSE 0 END) as others
            FROM image_classification_results
            GROUP BY district
            ORDER BY total DESC
            LIMIT 15
        """)
        icr_rows = cursor.fetchall()
        if icr_rows:
            print(f"{'District':<25} | {'Total':>8} | {'Bills':>8} | {'Others':>8}")
            print("-" * 56)
            for row in icr_rows:
                print(f"{(row[0] or 'Unknown'):<25} | {row[1]:>8,} | {row[2]:>8,} | {row[3]:>8,}")
            if len(icr_rows) == 15:
                print("  ... (showing top 15 districts)")

    print("\n" + "=" * 80)
    cursor.close()
    conn.close()


if __name__ == "__main__":
    if "--migrate" in sys.argv:
        ensure_date_columns()
    else:
        print_status_report()

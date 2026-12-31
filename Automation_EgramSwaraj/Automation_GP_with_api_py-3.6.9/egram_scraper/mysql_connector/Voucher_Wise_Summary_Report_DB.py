import re
import mysql.connector
from datetime import datetime

import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config

DB_CONFIG = config.DB_CONFIG


def _connect():
    return mysql.connector.connect(**DB_CONFIG)


def ensureTables():
    """Tables create karta hai agar exist nahi karti. Ek baar call karo script start pe."""
    conn = _connect()
    cursor = conn.cursor()
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS voucher_wise_summary_report (
        sno INT AUTO_INCREMENT PRIMARY KEY,
        financial_year VARCHAR(25),
        month VARCHAR(25),
        district VARCHAR(100),
        block VARCHAR(100),
        village VARCHAR(100),
        village_code INT,
        type_of_transaction VARCHAR(100),
        activity_code VARCHAR(100),
        activity_name VARCHAR(255),
        scheme_name VARCHAR(255),
        voucher_date DATE,
        voucher_no VARCHAR(100),
        voucher_id VARCHAR(50),
        account_head TEXT,
        amount_in_rs DECIMAL(18,2),
        particulars TEXT,
        file_url TEXT,
        voucher_details_url VARCHAR(500),
        UNIQUE KEY uq_voucher_url (voucher_details_url)
    )
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS voucher_wise_summary_report_payment (
        sno INT AUTO_INCREMENT PRIMARY KEY,
        vwsr_sno INT,
        mode VARCHAR(100),
        details TEXT,
        name TEXT,
        amount DECIMAL(18,2)
    )
    """)

    try:
        cursor.execute("ALTER TABLE voucher_wise_summary_report MODIFY COLUMN amount_in_rs DECIMAL(18,2)")
    except Exception:
        pass

    try:
        cursor.execute("ALTER TABLE voucher_wise_summary_report_payment MODIFY COLUMN amount DECIMAL(18,2)")
    except Exception:
        pass

    conn.commit()

    # Create index on village_code for faster lookups (safe check for duplicate)
    try:
        cursor.execute("CREATE INDEX idx_village_code ON voucher_wise_summary_report(village_code)")
        conn.commit()
    except mysql.connector.Error as err:
        if err.errno == 1061:  # Duplicate key name (index already exists)
            pass
        else:
            print(f"[DB INFO] Could not create index idx_village_code: {err}")

    # Create index on activity_code for faster updates (safe check for duplicate)
    try:
        cursor.execute("CREATE INDEX idx_activity_code ON voucher_wise_summary_report(activity_code)")
        conn.commit()
    except mysql.connector.Error as err:
        if err.errno == 1061:
            pass
        else:
            print(f"[DB INFO] Could not create index idx_activity_code: {err}")

    # Create index on voucher_no for faster exports and updates
    try:
        cursor.execute("CREATE INDEX idx_voucher_no ON voucher_wise_summary_report(voucher_no)")
        conn.commit()
    except mysql.connector.Error as err:
        if err.errno == 1061:
            pass
        else:
            print(f"[DB INFO] Could not create index idx_voucher_no: {err}")

    # Ensure voucher_id column exists (migration for existing tables)
    try:
        cursor.execute("SHOW COLUMNS FROM voucher_wise_summary_report LIKE 'voucher_id'")
        if not cursor.fetchone():
            cursor.execute("ALTER TABLE voucher_wise_summary_report ADD COLUMN voucher_id VARCHAR(50) AFTER voucher_no")
            conn.commit()
            print("[DB] Added column `voucher_id` to `voucher_wise_summary_report`.")
    except Exception as e:
        print(f"[DB INFO] Could not add voucher_id column: {e}")

    # Create index on voucher_id for fast lookups
    try:
        cursor.execute("CREATE INDEX idx_voucher_id ON voucher_wise_summary_report(voucher_id)")
        conn.commit()
    except mysql.connector.Error as err:
        if err.errno == 1061:
            pass
        else:
            print(f"[DB INFO] Could not create index idx_voucher_id: {err}")

    cursor.close()
    conn.close()


def _parse_voucher_date(date_raw):
    if not date_raw or not isinstance(date_raw, str):
        return None
    date_str = date_raw.strip()
    if not date_str:
        return None
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%y", "%d-%m-%y"):
        try:
            return datetime.strptime(date_str, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return None


def insertData(data, conn=None):
    close_conn = False
    if conn is None:
        conn = _connect()
        close_conn = True
    cursor = conn.cursor()

    insert_query = """
    INSERT IGNORE INTO voucher_wise_summary_report (
        financial_year, month, district, block, village, village_code, type_of_transaction,
        activity_code, activity_name, scheme_name, voucher_date, voucher_no, voucher_id, account_head,
        amount_in_rs, particulars, file_url, voucher_details_url
    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """

    insert_query2 = """
    INSERT INTO voucher_wise_summary_report_payment (
        vwsr_sno, mode, details, name, amount
    ) VALUES (%s, %s, %s, %s, %s)
    """

    skipped = 0

    for row in data:
        try:
            text = row.get("Activity Code", "")
            parts = [x.strip() for x in text.split("|", 1)]
            if len(parts) == 2:
                code, name = parts
            else:
                code = parts[0]
                name = None

            voucher_date_str = row.get("Voucher Date") or row.get("VoucherDate") or row.get("Date")
            voucher_date = _parse_voucher_date(voucher_date_str)

            voucher_id = row.get("voucher_id")
            if not voucher_id:
                # Fallback: extract from voucher_details_url (e.g. paymentVoucherDetail.do?...&voucherID=1466766)
                v_url = row.get("voucher_details_url", "")
                m = re.search(r'[?&]voucherID=([^&#]+)', v_url, re.IGNORECASE)
                voucher_id = m.group(1).strip() if m else None

            amt_raw = str(row.get("Amount (in Rs.)", "")).replace(",", "").replace("₹", "").replace("Rs.", "").replace("Rs", "").strip()
            try:
                amt_cleaned = f"{float(amt_raw):.2f}" if amt_raw else None
            except ValueError:
                amt_cleaned = None

            values = (
                row.get("Financial Year"),
                row.get("Month"),
                row.get("Zilla Panchayat and Equivalent"),
                row.get("Block Panchayat and Equivalent"),
                row.get("Village Panchayat and Equivalent"),
                row.get("village_code"),
                row.get("Type Of Transaction"),
                code,
                name,
                row.get("Scheme Name"),
                voucher_date,
                row.get("Voucher No"),
                voucher_id,
                row.get("Account Head"),
                amt_cleaned,
                row.get("Particulars"),
                row.get("real_file_url"),
                row.get("voucher_details_url"),
            )
            cursor.execute(insert_query, values)

            vwsr_sno = cursor.lastrowid
            if vwsr_sno:
                for pay in row.get("payments", []):
                    pay_amt_raw = str(pay.get("amount", "")).replace(",", "").replace("₹", "").replace("Rs.", "").replace("Rs", "").strip()
                    try:
                        pay_amt_cleaned = f"{float(pay_amt_raw):.2f}" if pay_amt_raw else "0.00"
                    except ValueError:
                        pay_amt_cleaned = "0.00"

                    values2 = (
                        vwsr_sno,
                        pay.get("mode"),
                        pay.get("details"),
                        pay.get("name"),
                        pay_amt_cleaned,
                    )
                    cursor.execute(insert_query2, values2)

        except KeyError as ke:
            skipped += 1
            print(f"[SKIP ROW] {row.get('voucher_details_url', '?')} -> Missing required field in scraped page: {ke}")
            continue
        except Exception as e:
            skipped += 1
            print(f"[SKIP ROW] {row.get('voucher_details_url', '?')} -> Unexpected error: {e}")
            continue

    conn.commit()
    cursor.close()
    if close_conn:
        conn.close()

    if skipped:
        print(f"[insertData] {skipped} row(s) skipped due to errors out of {len(data)}")


def getExistingVoucherUrls(village_code=None):
    conn = _connect()
    cursor = conn.cursor()
    ensureTables()
    if village_code is None:
        cursor.execute("SELECT voucher_details_url FROM voucher_wise_summary_report WHERE voucher_details_url IS NOT NULL")
    else:
        cursor.execute("SELECT voucher_details_url FROM voucher_wise_summary_report WHERE village_code = %s AND voucher_details_url IS NOT NULL", (village_code,))
    urls = {row[0] for row in cursor.fetchall()}
    cursor.close()
    conn.close()
    return urls


def _build_district_clause(district_filter, prefix=" AND"):
    """Builds case-insensitive district matching with prefix fallback.
    Matches 'Agra' -> 'Agra', 'kanpur' -> 'Kanpur Dehat' & 'Kanpur Nagar'.
    """
    if not district_filter:
        return "", []
    districts = [district_filter] if isinstance(district_filter, str) else list(district_filter)
    clauses = []
    params = []
    for d in districts:
        d_clean = d.strip().lower()
        clauses.append("(LOWER(district) = %s OR LOWER(district) LIKE %s)")
        params.extend([d_clean, f"{d_clean}%"])
    return f"{prefix} ({' OR '.join(clauses)})", params


def getActivityCodes(district_filter=None):
    conn = _connect()
    cursor = conn.cursor(dictionary=True)
    
    # Ensure column exists for tracking
    try:
        cursor.execute("ALTER TABLE voucher_wise_summary_report ADD COLUMN activity_details_fetched INT DEFAULT 0")
        conn.commit()
    except:
        pass
    
    query = """
        SELECT DISTINCT activity_code, financial_year, village_code 
        FROM voucher_wise_summary_report 
        WHERE (activity_details_fetched IS NULL OR activity_details_fetched = 0) 
          AND activity_code IS NOT NULL 
          AND activity_code != ''
    """
    params = []
    d_sql, d_params = _build_district_clause(district_filter, prefix=" AND")
    query += d_sql
    params.extend(d_params)

    cursor.execute(query, tuple(params))
    data = cursor.fetchall()
    
    for row in data:
        # Convert financial_year (e.g. 2024-2025) to plan_code integer (2024)
        if row['financial_year'] and '-' in str(row['financial_year']):
            row['plan_code'] = int(str(row['financial_year']).split('-')[0])
        else:
            try:
                row['plan_code'] = int(row['financial_year'])
            except (ValueError, TypeError):
                row['plan_code'] = 0
                
    cursor.close()
    conn.close()
    return data


def getTotalActivityCount(district_filter=None):
    conn = _connect()
    cursor = conn.cursor()
    query = """
        SELECT COUNT(DISTINCT activity_code) 
        FROM voucher_wise_summary_report 
        WHERE activity_code IS NOT NULL 
          AND activity_code != ''
    """
    params = []
    d_sql, d_params = _build_district_clause(district_filter, prefix=" AND")
    query += d_sql
    params.extend(d_params)

    cursor.execute(query, tuple(params))
    count = cursor.fetchone()[0]
    cursor.close()
    conn.close()
    return count

def updateActivityDetailsFetched(activity_code, status=1, conn=None):
    if activity_code:
        updateActivityDetailsFetchedBatch([activity_code], status=status, conn=conn)

def updateActivityDetailsFetchedBatch(activity_codes, status=1, conn=None):
    if not activity_codes:
        return
    close_conn = False
    if conn is None:
        conn = _connect()
        close_conn = True
    cursor = conn.cursor()
    format_strings = ','.join(['%s'] * len(activity_codes))
    cursor.execute(f"UPDATE voucher_wise_summary_report SET activity_details_fetched = %s WHERE activity_code IN ({format_strings})", (status,) + tuple(activity_codes))
    conn.commit()
    cursor.close()
    if close_conn:
        conn.close()


def getExpenditurePendingActivities(district_filter=None):
    """Expenditure_Details_Report_fast.py ke liye:
    Un activities ko laata hai jinke expenditure details abhi fetch nahi hue.
    Returns list of dicts with keys: activity_code, plan_code, village_code
    """
    conn = _connect()
    cursor = conn.cursor(dictionary=True)

    # Ensure tracking and date columns exist
    try:
        cursor.execute(
            "ALTER TABLE voucher_wise_summary_report "
            "ADD COLUMN expenditure_details_fetched INT DEFAULT 0"
        )
        conn.commit()
    except Exception:
        pass

    try:
        cursor.execute(
            "ALTER TABLE voucher_wise_summary_report "
            "ADD COLUMN expenditure_fetched_date DATETIME NULL"
        )
        conn.commit()
    except Exception:
        pass

    query = """
        SELECT DISTINCT activity_code, financial_year, village_code
        FROM voucher_wise_summary_report
        WHERE (expenditure_details_fetched IS NULL OR expenditure_details_fetched = 0)
          AND activity_code IS NOT NULL
          AND activity_code != ''
    """
    params = []
    d_sql, d_params = _build_district_clause(district_filter, prefix=" AND")
    query += d_sql
    params.extend(d_params)

    cursor.execute(query, tuple(params))
    data = cursor.fetchall()

    for row in data:
        # Convert financial_year (e.g. '2024-2025') to plan_code integer (2024)
        fy = row.get('financial_year', '')
        if fy and '-' in str(fy):
            row['plan_code'] = int(str(fy).split('-')[0])
        else:
            try:
                row['plan_code'] = int(fy)
            except (ValueError, TypeError):
                row['plan_code'] = 0

    cursor.close()
    conn.close()
    return data


def getTotalExpenditureActivityCount(district_filter=None):
    conn = _connect()
    cursor = conn.cursor()
    query = """
        SELECT COUNT(DISTINCT activity_code) 
        FROM voucher_wise_summary_report 
        WHERE activity_code IS NOT NULL 
          AND activity_code != ''
    """
    params = []
    d_sql, d_params = _build_district_clause(district_filter, prefix=" AND")
    query += d_sql
    params.extend(d_params)

    cursor.execute(query, tuple(params))
    count = cursor.fetchone()[0]
    cursor.close()
    conn.close()
    return count


def updateExpenditureDetailsFetched(activity_code, status=1, conn=None):
    """Legacy single wrapper."""
    if activity_code:
        updateExpenditureDetailsFetchedBatch([activity_code], status=status, conn=conn)

def updateExpenditureDetailsFetchedBatch(activity_codes, status=1, conn=None):
    if not activity_codes:
        return
    close_conn = False
    if conn is None:
        conn = _connect()
        close_conn = True
    cursor = conn.cursor()
    format_strings = ','.join(['%s'] * len(activity_codes))
    cursor.execute(
        f"UPDATE voucher_wise_summary_report "
        f"SET expenditure_details_fetched = %s, expenditure_fetched_date = NOW() "
        f"WHERE activity_code IN ({format_strings})",
        (status,) + tuple(activity_codes)
    )
    conn.commit()
    cursor.close()
    if close_conn:
        conn.close()


def resetExpenditureDetailsFetched(district_filter=None):
    """Reset expenditure_details_fetched flag to 0 for re-fetching."""
    conn = _connect()
    cursor = conn.cursor()
    query = "UPDATE voucher_wise_summary_report SET expenditure_details_fetched = 0"
    params = []
    d_sql, d_params = _build_district_clause(district_filter, prefix=" WHERE")
    query += d_sql
    params.extend(d_params)
    cursor.execute(query, tuple(params))
    conn.commit()
    updated = cursor.rowcount
    cursor.close()
    conn.close()
    print(f"[EXPENDITURE RESET] Reset expenditure flags for {updated} rows.")
    return updated

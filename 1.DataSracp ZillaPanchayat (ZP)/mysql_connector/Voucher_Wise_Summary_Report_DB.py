import mysql.connector
from datetime import datetime

import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config

DB_CONFIG = config.DB_CONFIG


def _connect():
    return mysql.connector.connect(**DB_CONFIG)


def ensureTables(conn=None):
    close_conn = False
    if conn is None:
        conn = _connect()
        close_conn = True
    cursor = conn.cursor()

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS voucher_wise_summary_report (
        sno INT AUTO_INCREMENT PRIMARY KEY,
        financial_year VARCHAR(25),
        month VARCHAR(25),
        district VARCHAR(100),
        district_code INT,
        type_of_transaction VARCHAR(100),
        activity_code VARCHAR(100),
        activity_name VARCHAR(255),
        scheme_name VARCHAR(255),
        voucher_date DATE,
        voucher_no VARCHAR(100),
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
        cursor.execute("ALTER TABLE voucher_wise_summary_report ADD COLUMN district_code INT")
    except Exception:
        pass

    try:
        cursor.execute("ALTER TABLE voucher_wise_summary_report MODIFY COLUMN amount_in_rs DECIMAL(18,2)")
    except Exception:
        pass

    try:
        cursor.execute("ALTER TABLE voucher_wise_summary_report_payment MODIFY COLUMN amount DECIMAL(18,2)")
    except Exception:
        pass

    conn.commit()

    # Create index on district_code for faster lookups (safe check for duplicate)
    try:
        cursor.execute("CREATE INDEX idx_district_code ON voucher_wise_summary_report(district_code)")
        conn.commit()
    except mysql.connector.Error as err:
        if err.errno == 1061:  # Duplicate key name (index already exists)
            pass
        else:
            print(f"[DB INFO] Could not create index idx_district_code: {err}")

    # Create index on activity_code for faster updates (safe check for duplicate)
    try:
        cursor.execute("CREATE INDEX idx_activity_code ON voucher_wise_summary_report(activity_code)")
        conn.commit()
    except mysql.connector.Error as err:
        if err.errno == 1061:
            pass
        else:
            print(f"[DB INFO] Could not create index idx_activity_code: {err}")

    # Auto-repair any existing NULL district values from approved_action_plan_report
    try:
        cursor.execute("""
            UPDATE voucher_wise_summary_report v
            JOIN approved_action_plan_report a ON v.district_code = a.district_code
            SET v.district = a.district
            WHERE v.district IS NULL OR v.district = ''
        """)
        conn.commit()
    except Exception:
        pass

    # Ensure tracking columns exist
    try:
        cursor.execute("ALTER TABLE voucher_wise_summary_report ADD COLUMN activity_details_fetched INT DEFAULT 0")
    except Exception:
        pass

    try:
        cursor.execute("ALTER TABLE voucher_wise_summary_report ADD COLUMN expenditure_details_fetched INT DEFAULT 0")
    except Exception:
        pass

    # Auto-set status = 2 (Skip) for rows where activity_code is missing/NULL/0
    try:
        cursor.execute("""
            UPDATE voucher_wise_summary_report
            SET activity_details_fetched = 2
            WHERE (activity_code IS NULL OR activity_code = '' OR activity_code = '0')
              AND (activity_details_fetched = 0 OR activity_details_fetched IS NULL)
        """)
        cursor.execute("""
            UPDATE voucher_wise_summary_report
            SET expenditure_details_fetched = 2
            WHERE (activity_code IS NULL OR activity_code = '' OR activity_code = '0')
              AND (expenditure_details_fetched = 0 OR expenditure_details_fetched IS NULL)
        """)
        conn.commit()
    except Exception:
        pass

    cursor.close()
    if close_conn:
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
    if not data:
        return

    close_conn = False
    if conn is None:
        conn = _connect()
        close_conn = True
    cursor = conn.cursor()
    ensureTables(conn=conn)

    insert_query = """
    INSERT IGNORE INTO voucher_wise_summary_report (
        financial_year, month, district, district_code, type_of_transaction,
        activity_code, activity_name, scheme_name, voucher_date, voucher_no, account_head,
        amount_in_rs, particulars, file_url, voucher_details_url,
        activity_details_fetched, expenditure_details_fetched
    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """

    insert_query2 = """
    INSERT INTO voucher_wise_summary_report_payment (
        vwsr_sno, mode, details, name, amount
    ) VALUES (%s, %s, %s, %s, %s)
    """

    skipped = 0

    for row in data:
        try:
            # 1. District extraction with multiple HTML key fallbacks and DB fallback
            district_val = (
                row.get("Zilla Panchayat and Equivalent") or
                row.get("Zilla Panchayat & Equivalent") or
                row.get("District Panchayat and Equivalent") or
                row.get("District Panchayat & Equivalent") or
                row.get("Zilla Panchayat") or
                row.get("District Panchayat") or
                row.get("District Name") or
                row.get("District") or
                row.get("district") or
                row.get("district_name_db")
            )

            # 2. Activity Code & Name extraction
            activity_text = (
                row.get("Activity Code") or
                row.get("Activity Code & Name") or
                row.get("Activity Code / Name") or
                row.get("Work Code") or
                ""
            )
            code = None
            name = None
            if activity_text:
                parts = [x.strip() for x in activity_text.split("|", 1)]
                if len(parts) == 2:
                    code, name = parts[0], parts[1]
                else:
                    code = parts[0]
                    name = row.get("Activity Name") or row.get("Work Name") or None
            if not code or code == "" or code == "0":
                code = None
                act_status = 2
                exp_status = 2
            else:
                act_status = 0
                exp_status = 0

            if not name or name == "":
                name = None

            # 3. Voucher Date parsing
            voucher_date_str = row.get("Voucher Date") or row.get("VoucherDate") or row.get("Date")
            voucher_date = _parse_voucher_date(voucher_date_str)

            # 4. Amount extraction & fallback to payment table sum
            raw_amount = (
                row.get("Amount (in Rs.)") or
                row.get("Amount(in Rs.)") or
                row.get("Amount (in ₹)") or
                row.get("Voucher Amount (in Rs.)") or
                row.get("Voucher Amount") or
                row.get("Total Amount (in Rs.)") or
                row.get("Total Amount") or
                row.get("Amount (Rs.)") or
                row.get("Amount")
            )
            cleaned_amount = None
            if raw_amount:
                amt_str = str(raw_amount).replace(",", "").replace("₹", "").replace("Rs.", "").replace("Rs", "").strip()
                try:
                    val_float = float(amt_str)
                    if val_float > 0:
                        cleaned_amount = f"{val_float:.2f}"
                except ValueError:
                    pass

            # Fallback to payment breakdown sum if header amount is missing or 0
            if not cleaned_amount:
                pay_sum = 0.0
                for pay in row.get("payments", []):
                    p_amt = str(pay.get("amount", "")).replace(",", "").replace("₹", "").replace("Rs.", "").strip()
                    try:
                        pay_sum += float(p_amt)
                    except ValueError:
                        pass
                if pay_sum > 0:
                    cleaned_amount = f"{pay_sum:.2f}"
                else:
                    cleaned_amount = "0.00"

            values = (
                row.get("Financial Year"),
                row.get("Month"),
                district_val,
                row.get("district_code"),
                row.get("Type Of Transaction"),
                code,
                name,
                row.get("Scheme Name"),
                voucher_date,
                row.get("Voucher No"),
                row.get("Account Head"),
                cleaned_amount,
                row.get("Particulars"),
                row.get("real_file_url"),
                row.get("voucher_details_url"),
                act_status,
                exp_status,
            )
            cursor.execute(insert_query, values)

            vwsr_sno = cursor.lastrowid
            if vwsr_sno:
                for pay in row.get("payments", []):
                    pay_amt_str = str(pay.get("amount", "")).replace(",", "").replace("₹", "").replace("Rs.", "").strip()
                    try:
                        pay_amt_val = f"{float(pay_amt_str):.2f}"
                    except ValueError:
                        pay_amt_val = "0.00"
                    values2 = (
                        vwsr_sno,
                        pay.get("mode"),
                        pay.get("details"),
                        pay.get("name"),
                        pay_amt_val,
                    )
                    cursor.execute(insert_query2, values2)

        except Exception as e:
            skipped += 1
            print(f"[SKIP ROW] {row.get('voucher_details_url', '?')} -> {e}")
            continue

    conn.commit()
    cursor.close()
    if close_conn:
        conn.close()

    if skipped:
        print(f"[insertData] {skipped} row(s) skipped due to errors out of {len(data)}")


def getExistingVoucherUrls(district_code=None):
    conn = _connect()
    cursor = conn.cursor()
    ensureTables(conn=conn)
    if district_code is None:
        cursor.execute("SELECT voucher_details_url FROM voucher_wise_summary_report WHERE voucher_details_url IS NOT NULL")
    else:
        cursor.execute("SELECT voucher_details_url FROM voucher_wise_summary_report WHERE district_code = %s AND voucher_details_url IS NOT NULL", (district_code,))
    urls = {row[0] for row in cursor.fetchall()}
    cursor.close()
    conn.close()
    return urls


def getActivityCodes(district_filter=None):
    conn = _connect()
    cursor = conn.cursor(dictionary=True)
    
    # Ensure column exists for tracking
    try:
        cursor.execute("ALTER TABLE voucher_wise_summary_report ADD COLUMN activity_details_fetched INT DEFAULT 0")
        conn.commit()
    except:
        pass
    
    if district_filter is None:
        cursor.execute("""
            SELECT DISTINCT activity_code, financial_year, district_code 
            FROM voucher_wise_summary_report 
            WHERE activity_details_fetched = 0 
              AND activity_code IS NOT NULL 
              AND activity_code != ''
        """)
    else:
        districts = [district_filter] if isinstance(district_filter, str) else list(district_filter)
        clauses = []
        params = []
        for d in districts:
            d_clean = d.strip().lower()
            clauses.append("(LOWER(district) = %s OR LOWER(district) LIKE %s)")
            params.extend([d_clean, f"{d_clean} %"])

        where_clause = " OR ".join(clauses)
        cursor.execute(f"""
            SELECT DISTINCT activity_code, financial_year, district_code 
            FROM voucher_wise_summary_report 
            WHERE activity_details_fetched = 0 
              AND activity_code IS NOT NULL 
              AND activity_code != ''
              AND ({where_clause})
        """, tuple(params))
    
    data = cursor.fetchall()
    
    for row in data:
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
    conn = _connect()
    cursor = conn.cursor(dictionary=True)
    
    # Ensure tracking and date columns exist
    try:
        cursor.execute("ALTER TABLE voucher_wise_summary_report ADD COLUMN expenditure_details_fetched INT DEFAULT 0")
        conn.commit()
    except:
        pass

    try:
        cursor.execute("ALTER TABLE voucher_wise_summary_report ADD COLUMN expenditure_fetched_date DATETIME NULL")
        conn.commit()
    except:
        pass
    
    if district_filter is None:
        cursor.execute("""
            SELECT DISTINCT activity_code, financial_year, district_code 
            FROM voucher_wise_summary_report 
            WHERE (expenditure_details_fetched IS NULL OR expenditure_details_fetched = 0) 
              AND activity_code IS NOT NULL 
              AND activity_code != ''
        """)
    else:
        districts = [district_filter] if isinstance(district_filter, str) else list(district_filter)
        clauses = []
        params = []
        for d in districts:
            d_clean = d.strip().lower()
            clauses.append("(LOWER(district) = %s OR LOWER(district) LIKE %s)")
            params.extend([d_clean, f"{d_clean}%"])

        where_clause = " OR ".join(clauses)
        cursor.execute(f"""
            SELECT DISTINCT activity_code, financial_year, district_code 
            FROM voucher_wise_summary_report 
            WHERE (expenditure_details_fetched IS NULL OR expenditure_details_fetched = 0) 
              AND activity_code IS NOT NULL 
              AND activity_code != ''
              AND ({where_clause})
        """, tuple(params))

    data = cursor.fetchall()
    
    for row in data:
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


def updateExpenditureDetailsFetched(activity_code, status=1, conn=None):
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
        (status,) + tuple(activity_codes),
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
    if district_filter:
        districts = [district_filter] if isinstance(district_filter, str) else list(district_filter)
        clauses = []
        for d in districts:
            d_clean = d.strip().lower()
            clauses.append("(LOWER(district) = %s OR LOWER(district) LIKE %s)")
            params.extend([d_clean, f"{d_clean}%"])
        query += f" WHERE ({' OR '.join(clauses)})"
    cursor.execute(query, tuple(params))
    conn.commit()
    updated = cursor.rowcount
    cursor.close()
    conn.close()
    print(f"[EXPENDITURE RESET] Reset expenditure flags for {updated} rows.")
    return updated


def getTotalActivityCount(district_filter=None):
    conn = _connect()
    cursor = conn.cursor()
    if district_filter is None:
        cursor.execute("SELECT COUNT(DISTINCT activity_code) FROM voucher_wise_summary_report WHERE activity_code IS NOT NULL AND activity_code != ''")
    else:
        districts = [district_filter] if isinstance(district_filter, str) else list(district_filter)
        clauses = []
        params = []
        for d in districts:
            d_clean = d.strip().lower()
            clauses.append("(LOWER(district) = %s OR LOWER(district) LIKE %s)")
            params.extend([d_clean, f"{d_clean} %"])
        where_clause = " OR ".join(clauses)
        cursor.execute(f"SELECT COUNT(DISTINCT activity_code) FROM voucher_wise_summary_report WHERE activity_code IS NOT NULL AND activity_code != '' AND ({where_clause})", tuple(params))
    count = cursor.fetchone()[0]
    cursor.close()
    conn.close()
    return count or 0


def getTotalExpenditureActivityCount(district_filter=None):
    return getTotalActivityCount(district_filter=district_filter)

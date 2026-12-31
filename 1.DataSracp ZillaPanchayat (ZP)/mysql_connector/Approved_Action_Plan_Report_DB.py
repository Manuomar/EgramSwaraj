"""
Approved_Action_Plan_Report_DB.py  (ZILLA PANCHAYAT VERSION)
=======================================================================
Zilla Panchayat action plan table (district list & status flags).
"""

import mysql.connector
import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config

DB_CONFIG = config.DB_CONFIG


def _connect():
    return mysql.connector.connect(**DB_CONFIG)


_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS approved_action_plan_report (
    sno INT AUTO_INCREMENT PRIMARY KEY,
    plan_year INT,
    district VARCHAR(100),
    district_code INT UNIQUE,
    get_voucher_details TINYINT DEFAULT 0,
    get_photo_details TINYINT DEFAULT 0
)
"""

_ADD_PHOTO_COL_SQL = """
ALTER TABLE approved_action_plan_report
ADD COLUMN IF NOT EXISTS get_photo_details TINYINT DEFAULT 0
"""


def _ensure_table(cursor):
    cursor.execute(_CREATE_TABLE_SQL)
    try:
        cursor.execute(_ADD_PHOTO_COL_SQL)
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE approved_action_plan_report ADD COLUMN voucher_fetched_from DATE NULL")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE approved_action_plan_report ADD COLUMN voucher_fetched_to DATE NULL")
    except Exception:
        pass


def insertData(data, conn=None):
    """Step 1 district list insert."""
    if not data:
        return
    close_conn = False
    if conn is None:
        conn = _connect()
        close_conn = True
    cursor = conn.cursor()
    _ensure_table(cursor)

    insert_query = """
    INSERT IGNORE INTO approved_action_plan_report (
        plan_year, district, district_code
    ) VALUES (%s, %s, %s)
    """

    values_list = []
    for row in data:
        values = (
            row["plan_year"],
            row["district"],
            int(row["district_code"])
        )
        values_list.append(values)

    if values_list:
        cursor.executemany(insert_query, values_list)

    conn.commit()
    cursor.close()
    if close_conn:
        conn.close()


def getData2(district_filter=None):
    """Un districts ki list deta hai jinka voucher data abhi fetch nahi hua (get_voucher_details = 0)."""
    conn = _connect()
    cursor = conn.cursor(dictionary=True)
    _ensure_table(cursor)

    if district_filter is None:
        cursor.execute(
            "SELECT * FROM approved_action_plan_report WHERE get_voucher_details = 0"
        )
    else:
        districts = [district_filter] if isinstance(district_filter, str) else list(district_filter)
        clauses = []
        params = []
        for d in districts:
            d_clean = d.strip().lower()
            clauses.append("(LOWER(district) = %s OR LOWER(district) LIKE %s)")
            params.extend([d_clean, f"{d_clean} %"])

        where_clause = " OR ".join(clauses)
        cursor.execute(
            f"SELECT * FROM approved_action_plan_report WHERE get_voucher_details = 0 AND ({where_clause})",
            tuple(params),
        )

    result = cursor.fetchall()
    conn.commit()
    cursor.close()
    conn.close()
    return result


def updateVoucherDetails(district_code, conn=None):
    """District ko 'voucher fetch ho gaya' mark karta hai."""
    close_conn = False
    if conn is None:
        conn = _connect()
        close_conn = True
    cursor = conn.cursor()
    _ensure_table(cursor)
    cursor.execute(
        "UPDATE approved_action_plan_report SET get_voucher_details=1 WHERE district_code=%s",
        (district_code,),
    )
    conn.commit()
    cursor.close()
    if close_conn:
        conn.close()


def getDataPhoto(district_filter=None):
    """Un districts ki list deta hai jinka photo data abhi fetch nahi hua (get_photo_details = 0)."""
    conn = _connect()
    cursor = conn.cursor(dictionary=True)
    _ensure_table(cursor)

    if district_filter is None:
        cursor.execute(
            "SELECT * FROM approved_action_plan_report WHERE get_photo_details = 0"
        )
    else:
        districts = [district_filter] if isinstance(district_filter, str) else list(district_filter)
        clauses = []
        params = []
        for d in districts:
            d_clean = d.strip().lower()
            clauses.append("(LOWER(district) = %s OR LOWER(district) LIKE %s)")
            params.extend([d_clean, f"{d_clean} %"])

        where_clause = " OR ".join(clauses)
        cursor.execute(
            f"SELECT * FROM approved_action_plan_report WHERE get_photo_details = 0 AND ({where_clause})",
            tuple(params),
        )

    result = cursor.fetchall()
    conn.commit()
    cursor.close()
    conn.close()
    return result


def updatePhotoDetails(district_code, conn=None):
    """District ko 'photo fetch ho gaya' mark karta hai."""
    close_conn = False
    if conn is None:
        conn = _connect()
        close_conn = True
    cursor = conn.cursor()
    _ensure_table(cursor)
    cursor.execute(
        "UPDATE approved_action_plan_report SET get_photo_details=1 WHERE district_code=%s",
        (district_code,),
    )
    conn.commit()
    cursor.close()
    if close_conn:
        conn.close()


def getTotalDistrictCount():
    """Total rows in approved_action_plan_report table (total districts found)."""
    conn = _connect()
    cursor = conn.cursor()
    _ensure_table(cursor)
    cursor.execute("SELECT COUNT(*) FROM approved_action_plan_report")
    count = cursor.fetchone()[0]
    cursor.close()
    conn.close()
    return count


def resetFlags(district_filter=None):
    """Reset get_voucher_details=0 and get_photo_details=0 in approved_action_plan_report."""
    conn = _connect()
    cursor = conn.cursor()
    _ensure_table(cursor)
    query = "UPDATE approved_action_plan_report SET get_voucher_details = 0, get_photo_details = 0"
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
    return updated


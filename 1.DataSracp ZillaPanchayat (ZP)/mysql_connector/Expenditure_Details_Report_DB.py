"""
Expenditure_Details_Report_DB.py  (ZILLA PANCHAYAT VERSION)
============================================================
MySQL connector for Expenditure Details.
"""

import mysql.connector

import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config

DB_CONFIG = config.DB_CONFIG

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS view_activity_details_expenditure_details (
    sno INT AUTO_INCREMENT PRIMARY KEY,
    district_code INT,
    plan_code INT,
    activity_code INT,
    scheme_name VARCHAR(255),
    component_name VARCHAR(255),
    voucher_no VARCHAR(100),
    expenditure_amount DECIMAL(15,2) NULL,
    voucher_type VARCHAR(100),
    payment_done_by VARCHAR(100),
    status VARCHAR(100),
    UNIQUE KEY uq_expenditure (activity_code, voucher_no, expenditure_amount)
)
"""

_INSERT_SQL = """
INSERT INTO view_activity_details_expenditure_details (
    district_code,
    plan_code,
    activity_code,
    scheme_name,
    component_name,
    voucher_no,
    expenditure_amount,
    voucher_type,
    payment_done_by,
    status
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON DUPLICATE KEY UPDATE
    district_code = VALUES(district_code),
    plan_code = VALUES(plan_code),
    scheme_name = VALUES(scheme_name),
    component_name = VALUES(component_name),
    voucher_type = VALUES(voucher_type),
    payment_done_by = VALUES(payment_done_by),
    status = VALUES(status)
"""


def _connect():
    return mysql.connector.connect(**DB_CONFIG)


def ensureTable(conn=None):
    close_conn = False
    if conn is None:
        conn = _connect()
        close_conn = True
    cursor = conn.cursor()
    try:
        cursor.execute(_CREATE_TABLE_SQL)
        try:
            cursor.execute("ALTER TABLE view_activity_details_expenditure_details ADD COLUMN district_code INT")
        except Exception:
            pass
        conn.commit()
    finally:
        cursor.close()
        if close_conn:
            conn.close()


def _parse_row(row):
    try:
        expenditure_str = str(row.get("Expenditure") or "").replace(",", "").strip()
        expenditure_amount = float(expenditure_str) if expenditure_str else None
    except Exception:
        expenditure_amount = None

    return (
        int(row.get("district_code", 0)),
        int(row.get("plan_code", 0)),
        int(row.get("activity_code", 0)),
        row.get("Scheme Name"),
        row.get("Component Name"),
        row.get("Voucher No."),
        expenditure_amount,
        row.get("Voucher Type"),
        row.get("Payment done by"),
        row.get("Status"),
    )


def insertDataBatch(rows, conn=None):
    if not rows:
        return

    values_list = []
    for row in rows:
        try:
            values_list.append(_parse_row(row))
        except Exception as e:
            print(f"[DB] Row parse error for activity={row.get('activity_code')}: {e}")

    if not values_list:
        return

    close_conn = False
    if conn is None:
        conn = _connect()
        close_conn = True
    cursor = conn.cursor()
    try:
        cursor.executemany(_INSERT_SQL, values_list)
        conn.commit()
    finally:
        cursor.close()
        if close_conn:
            conn.close()


def insertData(data, conn=None):
    if not data:
        return
    rows = data.get("Expenditure Details", [])
    if rows:
        insertDataBatch(rows, conn=conn)

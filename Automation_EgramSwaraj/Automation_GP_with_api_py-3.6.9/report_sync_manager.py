"""
report_sync_manager.py — UNIFIED REPORT & DOWNLOAD TRACKER
============================================================
Handles:
  1. `report_invoice_classification` table creation and population from source tables
     (voucher_wise_summary_report + payment + image_classification_results).
  2. `data_sync_tracker` table to record:
     - Kab download kiya (download_completed_at)
     - Koun si date tk ke vouchers download kiye (voucher_date_from -> voucher_date_to)
     - Kitna data download hua (total_downloaded, total_classified)
"""

import sys
import os
import re
from datetime import datetime
import mysql.connector

# Ensure root directory is on path
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import master_config as cfg


def get_db_connection(database=None):
    """Returns a MySQL connection with utf8mb4 encoding."""
    db_name = database or cfg.DATABASE or cfg.DB_CONFIG.get("database", "egram_automation_test_live")
    config = cfg.DB_CONFIG.copy()
    config["database"] = db_name
    conn = mysql.connector.connect(**config)
    cursor = conn.cursor()
    cursor.execute("SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;")
    cursor.close()
    return conn


def ensure_database_exists(database=None):
    """Ensures that the target database exists."""
    target_db = database or cfg.DATABASE or cfg.DB_CONFIG.get("database", "egram_automation_test_live")
    server_cfg = cfg.DB_CONFIG.copy()
    server_cfg.pop("database", None)

    conn = mysql.connector.connect(**server_cfg)
    cursor = conn.cursor()
    cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{target_db}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;")
    cursor.close()
    conn.close()
    print(f"[DB] Database `{target_db}` ensured.")


def ensure_report_tables(conn=None):
    """
    Creates target report table and clean download tracker table.
    """
    close_conn = False
    if conn is None:
        conn = get_db_connection()
        close_conn = True

    cursor = conn.cursor()

    # 1. Target Unified Report Table: report_invoice_classification
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS report_invoice_classification (
        id                  BIGINT UNSIGNED PRIMARY KEY AUTO_INCREMENT,
        financial_year      VARCHAR(9) NOT NULL,
        district            VARCHAR(50) NOT NULL,
        block               VARCHAR(100) NOT NULL,
        village             VARCHAR(100) NOT NULL,
        village_code        VARCHAR(20) NOT NULL,

        -- voucher details
        voucher_number      VARCHAR(60) NOT NULL,
        voucher_id          VARCHAR(50) NULL,
        voucher_date        DATE NOT NULL,
        vendor_amount       INT(11) NOT NULL,
        vendor_name         VARCHAR(100) NOT NULL,

        scheme_name         VARCHAR(150) NULL,
        activity_code       VARCHAR(50) NULL,
        activity_name       VARCHAR(255) NULL,

        -- classification eg bill, muster roll, blank etc
        classification      VARCHAR(100) NOT NULL,
        confidence          DECIMAL(5,2) NULL,
        file_url            VARCHAR(255) NOT NULL,
        voucher_details_url VARCHAR(255) NOT NULL,

        -- below columns kept NULL per requirement
        division            VARCHAR(50)  NULL,
        image_group         VARCHAR(100) NULL,
        vendor_account_no   VARCHAR(100) NULL,
        status              VARCHAR(20)  NULL,
        matched             TINYINT(4)   NULL,
        master_master_sno   MEDIUMTEXT   NULL,
        master_master_count INT(11)      NULL,
        created_at          DATETIME     NULL,
        updated_at          DATETIME     NULL,

        -- activity & asset details
        asset_type                  VARCHAR(100) NULL,
        asset_category              VARCHAR(150) NULL,
        asset_sub_category          VARCHAR(150) NULL,
        focus_area                  VARCHAR(150) NULL,
        work_type                   VARCHAR(100) NULL,
        activity_description        TEXT NULL,
        activity_type               VARCHAR(100) NULL,
        activity_status             VARCHAR(50) NULL,
        asset_unit_type             VARCHAR(50) NULL,
        no_of_asset                 DECIMAL(10,2) NULL,
        physical_location_of_asset  VARCHAR(255) NULL,
        is_handpump_maintenance     TINYINT(1) DEFAULT 0,
        is_lighting_asset           TINYINT(1) DEFAULT 0,

        INDEX idx_voucher_url (voucher_details_url),
        INDEX idx_voucher_no (voucher_number),
        INDEX idx_voucher_id (voucher_id),
        INDEX idx_village_code (village_code),
        INDEX idx_district_block (district, block),
        INDEX idx_voucher_date (voucher_date),
        INDEX idx_match_lookup (village_code, voucher_number, voucher_date, vendor_amount, voucher_id),
        INDEX idx_created_at (created_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
    """)

    # Ensure voucher_id exists if table was created previously
    try:
        cursor.execute("SHOW COLUMNS FROM report_invoice_classification LIKE 'voucher_id'")
        if not cursor.fetchone():
            cursor.execute("ALTER TABLE report_invoice_classification ADD COLUMN voucher_id VARCHAR(50) NULL AFTER voucher_number")
            try:
                cursor.execute("CREATE INDEX idx_voucher_id ON report_invoice_classification(voucher_id)")
            except Exception:
                pass
            conn.commit()
            print("[TABLES] Added column `voucher_id` to `report_invoice_classification`.")
    except Exception:
        pass

    # Ensure activity columns exist in report_invoice_classification
    act_cols = [
        ("asset_type", "VARCHAR(100) NULL"),
        ("asset_category", "VARCHAR(150) NULL"),
        ("asset_sub_category", "VARCHAR(150) NULL"),
        ("focus_area", "VARCHAR(150) NULL"),
        ("work_type", "VARCHAR(100) NULL"),
        ("activity_description", "TEXT NULL"),
        ("activity_type", "VARCHAR(100) NULL"),
        ("activity_status", "VARCHAR(50) NULL"),
        ("asset_unit_type", "VARCHAR(50) NULL"),
        ("no_of_asset", "DECIMAL(10,2) NULL"),
        ("physical_location_of_asset", "VARCHAR(255) NULL"),
        ("is_handpump_maintenance", "TINYINT(1) DEFAULT 0"),
        ("is_lighting_asset", "TINYINT(1) DEFAULT 0"),
    ]
    for col_name, col_def in act_cols:
        try:
            cursor.execute(f"SHOW COLUMNS FROM report_invoice_classification LIKE '{col_name}'")
            if not cursor.fetchone():
                cursor.execute(f"ALTER TABLE report_invoice_classification ADD COLUMN {col_name} {col_def}")
                conn.commit()
                print(f"[TABLES] Added column `{col_name}` to `report_invoice_classification`.")
        except Exception as e:
            print(f"[TABLES INFO] Could not add column {col_name}: {e}")

    # Drop legacy unique key if present so duplicate amount/vendor transactions are preserved
    try:
        cursor.execute("SHOW INDEX FROM report_invoice_classification WHERE Key_name = 'uq_voucher_vendor'")
        has_uq = cursor.fetchall()
        if has_uq:
            cursor.execute("ALTER TABLE report_invoice_classification DROP INDEX uq_voucher_vendor")
            conn.commit()
            print("[TABLES] Dropped unique key `uq_voucher_vendor` to preserve all valid transactions.")
    except Exception:
        pass

    # 2. Download Tracker: data_sync_tracker
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS data_sync_tracker (
        id                          BIGINT UNSIGNED PRIMARY KEY AUTO_INCREMENT,
        batch_id                    VARCHAR(100) NOT NULL UNIQUE,
        financial_year              VARCHAR(9) NULL,
        voucher_date_from           DATE NULL,           -- Sabse purana voucher date
        voucher_date_to             DATE NULL,           -- Sabse naya voucher date (kis date tk download kiya)
        download_completed_at       DATETIME NULL,       -- Jab download kiya
        total_downloaded            INT DEFAULT 0,       -- Kitna data download hua
        total_classified            INT DEFAULT 0,       -- Kitna classify hua
        created_at                  DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at                  DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        INDEX idx_download_completed (download_completed_at),
        INDEX idx_voucher_dates (voucher_date_from, voucher_date_to)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
    """)

    # Clean up legacy item sync tracker table if exists
    try:
        cursor.execute("DROP TABLE IF EXISTS report_item_sync_tracker")
    except Exception:
        pass

    conn.commit()
    cursor.close()
    if close_conn:
        conn.close()
    print("[TABLES] Ensured `report_invoice_classification` and `data_sync_tracker` exist.")


def _clean_str(val, max_len=None):
    """Clean and safely truncate string for database insertion."""
    if val is None:
        return None
    s = str(val).strip()
    if max_len and len(s) > max_len:
        return s[:max_len]
    return s


def _clean_amount_int(val):
    """Safely convert amount to integer."""
    if val is None:
        return 0
    try:
        clean = str(val).replace(",", "").replace("₹", "").strip()
        return int(round(float(clean)))
    except (ValueError, TypeError):
        return 0


def populate_report_invoice_classification(
    conn=None,
    district_filter=None,
    financial_year=None,
    source_db=None,
    limit=None
):
    """
    Reads from raw scraper tables, joins vendor payments + AI classifications,
    and populates `report_invoice_classification` (status is NULL).
    Records download timestamp and voucher date range into `data_sync_tracker`.
    """
    close_conn = False
    if conn is None:
        conn = get_db_connection()
        close_conn = True

    ensure_report_tables(conn)
    cursor = conn.cursor(dictionary=True)

    src_db_prefix = f"`{source_db}`." if source_db else ""

    # Build query with optional filters
    where_clauses = ["1=1"]
    params = []

    if district_filter:
        if isinstance(district_filter, str):
            where_clauses.append("LOWER(v.district) = %s")
            params.append(district_filter.strip().lower())
        elif isinstance(district_filter, (list, tuple)):
            placeholders = ", ".join(["%s"] * len(district_filter))
            where_clauses.append(f"LOWER(v.district) IN ({placeholders})")
            params.extend([d.strip().lower() for d in district_filter])

    if financial_year:
        where_clauses.append("v.financial_year = %s")
        params.append(financial_year)

    where_sql = " AND ".join(where_clauses)
    limit_sql = f"LIMIT {int(limit)}" if limit else ""

    batch_id = f"BATCH_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    print(f"\n[REPORT BUILDER] Starting build for batch: {batch_id}")

    # Check if voucher_id column exists in source table
    cursor.execute("SHOW COLUMNS FROM voucher_wise_summary_report LIKE 'voucher_id'")
    v_id_select = "v.voucher_id," if cursor.fetchone() else "NULL as voucher_id,"

    query = f"""
    SELECT 
        v.sno as voucher_sno,
        v.financial_year,
        v.district,
        v.block,
        v.village,
        v.village_code,
        v.voucher_no,
        {v_id_select}
        v.voucher_date,
        v.amount_in_rs as voucher_total_amount,
        v.scheme_name,
        v.activity_code,
        COALESCE(act.activity_name, v.activity_name) as activity_name,
        v.file_url,
        v.voucher_details_url,
        p.sno as payment_id,
        p.name as vendor_name,
        p.amount as vendor_amount,
        p.mode as payment_mode,
        c.classification,
        c.confidence,
        c.created_at as classified_at,
        act.asset_type,
        act.asset_category,
        act.asset_sub_category,
        act.focus_area,
        act.work_type,
        act.activity_description,
        act.activity_type,
        act.activity_status,
        act.asset_unit_type,
        act.asset_no_of_unit as no_of_asset,
        act.asset_location as physical_location_of_asset
    FROM {src_db_prefix}voucher_wise_summary_report v
    LEFT JOIN {src_db_prefix}voucher_wise_summary_report_payment p ON p.vwsr_sno = v.sno
    LEFT JOIN {src_db_prefix}image_classification_results c ON c.voucher_sno = v.sno
    LEFT JOIN (
        SELECT 
            activity_code,
            asset_type,
            asset_category,
            asset_sub_category,
            focus_area,
            work_type,
            activity_name,
            activity_description,
            activity_type,
            activity_status,
            asset_unit_type,
            asset_no_of_unit,
            asset_location,
            ROW_NUMBER() OVER(PARTITION BY activity_code ORDER BY sno DESC) as rn
        FROM {src_db_prefix}view_activity_details_activity_details
    ) act ON act.activity_code = v.activity_code AND act.rn = 1
    WHERE {where_sql}
    ORDER BY v.sno ASC
    {limit_sql};
    """

    try:
        cursor.execute(query, params)
        rows = cursor.fetchall()
    except Exception as e:
        print(f"[ERROR] Failed to query source data: {e}")
        cursor.close()
        if close_conn:
            conn.close()
        return 0

    total_rows = len(rows)
    print(f"[REPORT BUILDER] Found {total_rows:,} candidate records from source tables.")

    if total_rows == 0:
        cursor.close()
        if close_conn:
            conn.close()
        return 0

    # Clean previous report records for targeted scope to keep re-runs clean without doubling
    try:
        clean_where = []
        clean_params = []
        if district_filter:
            if isinstance(district_filter, str):
                clean_where.append("LOWER(district) = %s")
                clean_params.append(district_filter.strip().lower())
            elif isinstance(district_filter, (list, tuple)):
                phs = ", ".join(["%s"] * len(district_filter))
                clean_where.append(f"LOWER(district) IN ({phs})")
                clean_params.extend([d.strip().lower() for d in district_filter])
        if financial_year:
            clean_where.append("financial_year = %s")
            clean_params.append(financial_year)

        if clean_where:
            cursor.execute(f"DELETE FROM report_invoice_classification WHERE {' AND '.join(clean_where)}", clean_params)
        else:
            cursor.execute("TRUNCATE TABLE report_invoice_classification")
        conn.commit()
    except Exception as e:
        print(f"[REPORT BUILDER NOTE] Scope clean: {e}")

    insert_sql = """
    INSERT INTO report_invoice_classification (
        financial_year, district, block, village, village_code,
        voucher_number, voucher_id, voucher_date, vendor_amount, vendor_name,
        scheme_name, activity_code, activity_name,
        classification, confidence, file_url, voucher_details_url,
        division, image_group, vendor_account_no, status,
        matched, master_master_sno, master_master_count,
        created_at, updated_at,
        asset_type, asset_category, asset_sub_category, focus_area, work_type,
        activity_description, activity_type, activity_status, asset_unit_type,
        no_of_asset, physical_location_of_asset, is_handpump_maintenance, is_lighting_asset
    ) VALUES (
        %s, %s, %s, %s, %s,
        %s, %s, %s, %s, %s,
        %s, %s, %s,
        %s, %s, %s, %s,
        %s, %s, %s, %s,
        %s, %s, %s,
        %s, %s,
        %s, %s, %s, %s, %s,
        %s, %s, %s, %s,
        %s, %s, %s, %s
    );
    """

    now = datetime.now()
    records_to_insert = []
    classified_count = 0

    for r in rows:
        fy = _clean_str(r.get("financial_year"), 9) or "2026-2027"
        district = _clean_str(r.get("district"), 50) or "Unknown"
        block = _clean_str(r.get("block"), 100) or "Unknown"
        village = _clean_str(r.get("village"), 100) or "Unknown"
        village_code = _clean_str(r.get("village_code"), 20) or "0"
        voucher_no = _clean_str(r.get("voucher_no"), 60) or "N/A"
        voucher_date = r.get("voucher_date") or now.date()

        v_amt = r.get("vendor_amount") if r.get("vendor_amount") is not None else r.get("v_amount")
        vendor_amount = _clean_amount_int(v_amt)
        vendor_name = _clean_str(r.get("vendor_name"), 100) or "Self / N/A"

        scheme_name = _clean_str(r.get("scheme_name"), 150)
        activity_code = _clean_str(r.get("activity_code"), 50)
        activity_name = _clean_str(r.get("activity_name"), 255)

        classification = _clean_str(r.get("classification"), 100) or "Pending"
        confidence = float(r.get("confidence")) if r.get("confidence") is not None else None
        if classification != "Pending":
            classified_count += 1

        file_url = _clean_str(r.get("file_url"), 255) or ""
        v_details_url = _clean_str(r.get("voucher_details_url"), 255) or ""

        voucher_id = _clean_str(r.get("voucher_id"), 50)
        if not voucher_id and v_details_url:
            m = re.search(r'[?&]voucherID=([^&#]+)', v_details_url, re.IGNORECASE)
            voucher_id = m.group(1).strip() if m else None

        sub_cat = str(r.get("asset_sub_category") or "").strip()
        w_type = str(r.get("work_type") or "").strip()
        sub_cat_l = sub_cat.lower()
        w_type_l = w_type.lower()
        is_hp = 1 if (("handpump" in sub_cat_l or "hand pump" in sub_cat_l) and "maintenance" in w_type_l) else 0

        # TODO: [LIGHTING ASSET LOGIC]
        # Yahan aap apna lighting asset ka logic likh sakte hain:
        # Example:
        #   is_light = 1 if ("light" in sub_cat_l or "lighting" in sub_cat_l or "solar" in sub_cat_l) else 0
        is_light = 0

        raw_no = r.get("no_of_asset")
        no_of_asset = None
        if raw_no is not None and str(raw_no).strip() != "":
            try:
                no_of_asset = float(raw_no)
            except (ValueError, TypeError):
                no_of_asset = None

        records_to_insert.append((
            fy, district, block, village, village_code,
            voucher_no, voucher_id, voucher_date, vendor_amount, vendor_name,
            scheme_name, activity_code, activity_name,
            classification, confidence, file_url, v_details_url,
            None,  # division
            None,  # image_group
            None,  # vendor_account_no
            None,  # status (kept NULL)
            None,  # matched
            None,  # master_master_sno
            None,  # master_master_count
            now,   # created_at
            now,   # updated_at
            _clean_str(r.get("asset_type"), 100),
            _clean_str(r.get("asset_category"), 150),
            _clean_str(r.get("asset_sub_category"), 150),
            _clean_str(r.get("focus_area"), 150),
            _clean_str(r.get("work_type"), 100),
            r.get("activity_description"),
            _clean_str(r.get("activity_type"), 100),
            _clean_str(r.get("activity_status"), 50),
            _clean_str(r.get("asset_unit_type"), 50),
            no_of_asset,
            _clean_str(r.get("physical_location_of_asset"), 255),
            is_hp,
            is_light,
        ))

    # Calculate min and max voucher dates for tracking
    valid_voucher_dates = [r[6] for r in records_to_insert if r[6] is not None]
    min_v_date = min(valid_voucher_dates) if valid_voucher_dates else None
    max_v_date = max(valid_voucher_dates) if valid_voucher_dates else None

    # Insert into report_invoice_classification in batches
    batch_size = 500
    inserted_count = 0

    for i in range(0, len(records_to_insert), batch_size):
        chunk = records_to_insert[i:i + batch_size]
        cursor.executemany(insert_sql, chunk)
        inserted_count += len(chunk)
    conn.commit()
    cursor.close()
    if close_conn:
        conn.close()

    print(f"[REPORT BUILDER] Successfully built `{inserted_count:,}` records in `report_invoice_classification`.")
    if min_v_date and max_v_date:
        print(f"[VOUCHER DATES] Voucher date range: {min_v_date} -> {max_v_date}")
    return inserted_count


def record_export_sync(conn=None):
    """
    Records an entry into `data_sync_tracker` ONLY when an export/download actually happens.
    """
    close_conn = False
    if conn is None:
        conn = get_db_connection()
        close_conn = True

    ensure_report_tables(conn)
    cursor = conn.cursor(dictionary=True)
    now = datetime.now()
    batch_id = f"EXPORT_{now.strftime('%Y%m%d_%H%M%S')}"

    # Query metrics from report_invoice_classification
    cursor.execute("""
        SELECT 
            COUNT(*) as total_rows,
            MIN(voucher_date) as min_date,
            MAX(voucher_date) as max_date,
            SUM(CASE WHEN classification != 'Pending' AND classification != '' THEN 1 ELSE 0 END) as total_cls
        FROM report_invoice_classification
    """)
    stats = cursor.fetchone()
    total_cnt = stats["total_rows"] if stats else 0
    min_d = stats["min_date"] if stats else None
    max_d = stats["max_date"] if stats else None
    cls_cnt = int(stats["total_cls"] or 0) if stats else 0

    if total_cnt > 0:
        cursor.execute("""
            INSERT INTO data_sync_tracker (
                batch_id, financial_year, voucher_date_from, voucher_date_to,
                download_completed_at, total_downloaded, total_classified
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (
            batch_id,
            cfg.FINANCIAL_YEAR or "2026",
            min_d,
            max_d,
            now,
            total_cnt,
            cls_cnt
        ))
        conn.commit()
        print(f"[EXPORT TRACKER] Recorded download/export in `data_sync_tracker`: Batch={batch_id}, Rows={total_cnt:,}, Dates={min_d} to {max_d}")

    cursor.close()
    if close_conn:
        conn.close()


def get_sync_status_summary(conn=None):
    """Get clean summary of download dates, voucher dates range, and record counts."""
    close_conn = False
    if conn is None:
        conn = get_db_connection()
        close_conn = True

    cursor = conn.cursor(dictionary=True)

    summary = {
        "report_total_records": 0,
        "earliest_download": None,
        "latest_download": None,
        "earliest_voucher_date": None,
        "latest_voucher_date": None,
        "batches": []
    }

    try:
        # Check report table
        cursor.execute("SHOW TABLES LIKE 'report_invoice_classification'")
        if cursor.fetchone():
            cursor.execute("SELECT COUNT(*) as cnt, MIN(voucher_date) as min_v, MAX(voucher_date) as max_v FROM report_invoice_classification")
            res = cursor.fetchone()
            if res:
                summary["report_total_records"] = res["cnt"] or 0
                summary["earliest_voucher_date"] = res["min_v"]
                summary["latest_voucher_date"] = res["max_v"]

        # Check download batches
        cursor.execute("SHOW TABLES LIKE 'data_sync_tracker'")
        if cursor.fetchone():
            cursor.execute("""
                SELECT 
                    MIN(download_completed_at) as min_dl,
                    MAX(download_completed_at) as max_dl,
                    MIN(voucher_date_from) as min_vf,
                    MAX(voucher_date_to) as max_vt
                FROM data_sync_tracker
            """)
            d_res = cursor.fetchone()
            if d_res:
                summary["earliest_download"] = d_res["min_dl"]
                summary["latest_download"] = d_res["max_dl"]
                if d_res["min_vf"]:
                    summary["earliest_voucher_date"] = d_res["min_vf"]
                if d_res["max_vt"]:
                    summary["latest_voucher_date"] = d_res["max_vt"]

            cursor.execute("""
                SELECT batch_id, financial_year, voucher_date_from, voucher_date_to,
                       download_completed_at, total_downloaded, total_classified
                FROM data_sync_tracker
                ORDER BY id DESC
                LIMIT 10
            """)
            summary["batches"] = cursor.fetchall()
    except Exception as e:
        print(f"[WARNING] Error fetching sync status: {e}")

    cursor.close()
    if close_conn:
        conn.close()
    return summary


def print_sync_status_report(conn=None):
    """Pretty prints the clean download report to terminal."""
    summary = get_sync_status_summary(conn)

    print("\n" + "=" * 80)
    print("           EGRAMSWARAJ DATA DOWNLOAD TRACKER REPORT")
    print(f"           Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 80)

    print(f"\n[1] REPORT TABLE (`report_invoice_classification`):")
    print(f"  * Total Report Rows          : {summary['report_total_records']:,}")
    print(f"  * Voucher Date Range Covered : {summary['earliest_voucher_date'] or 'N/A'} -> {summary['latest_voucher_date'] or 'N/A'}")

    print(f"\n[2] DOWNLOAD TIMESTAMPS:")
    print(f"  * First Download Timestamp   : {summary['earliest_download'] or 'N/A'}")
    print(f"  * Latest Download Timestamp  : {summary['latest_download'] or 'N/A'}")

    if summary["batches"]:
        print(f"\n[3] RECENT DOWNLOAD BATCHES:")
        print(f"  {'Batch ID':<25} {'FY':<10} {'Voucher Dates Range':<25} {'Downloaded':<12} {'Classified':<12}")
        print("  " + "-" * 88)
        for b in summary["batches"]:
            b_id = str(b.get("batch_id") or "")[:24]
            fy = str(b.get("financial_year") or "")[:9]
            v_from = str(b.get("voucher_date_from") or "")
            v_to = str(b.get("voucher_date_to") or "")
            v_range = f"{v_from} to {v_to}" if v_from and v_to else "N/A"
            v_range_str = v_range[:24]
            d_cnt = f"{b.get('total_downloaded') or 0:,}"
            c_cnt = f"{b.get('total_classified') or 0:,}"
            print(f"  {b_id:<25} {fy:<10} {v_range_str:<25} {d_cnt:<12} {c_cnt:<12}")

    print("=" * 80 + "\n")


def clone_tables_from_source(source_db="egram_automation_test", target_db=None):
    """Clones all scraper tables from source_db to target_db."""
    target_db = target_db or cfg.DATABASE or "egram_automation_test_live"
    print(f"\n[CLONE] Cloning tables from `{source_db}` -> `{target_db}`...")

    ensure_database_exists(target_db)

    conn = get_db_connection(target_db)
    cursor = conn.cursor()

    cursor.execute("SET FOREIGN_KEY_CHECKS = 0;")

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
        "m_actionsoft_photo_uploaded_report",
        "image_classification_results"
    ]

    for tbl in tables:
        try:
            cursor.execute(f"SHOW TABLES FROM `{source_db}` LIKE '{tbl}'")
            if not cursor.fetchone():
                print(f"  [-] Table `{tbl}` does not exist in `{source_db}`, skipping.")
                continue

            cursor.execute(f"CREATE TABLE IF NOT EXISTS `{target_db}`.`{tbl}` LIKE `{source_db}`.`{tbl}`;")
            cursor.execute(f"INSERT IGNORE INTO `{target_db}`.`{tbl}` SELECT * FROM `{source_db}`.`{tbl}`;")
            conn.commit()

            cursor.execute(f"SELECT COUNT(*) FROM `{target_db}`.`{tbl}`;")
            cnt = cursor.fetchone()[0]
            print(f"  [+] Cloned `{tbl}` -> {cnt:,} rows")
        except Exception as e:
            print(f"  [!] Error cloning `{tbl}`: {e}")

    cursor.execute("SET FOREIGN_KEY_CHECKS = 1;")
    conn.commit()

    ensure_report_tables(conn)
    cursor.close()
    conn.close()
    print(f"[CLONE] Completed cloning into `{target_db}`.\n")


if __name__ == "__main__":
    args = sys.argv[1:]

    if "--clone" in args:
        clone_tables_from_source()
    elif "--build" in args:
        populate_report_invoice_classification()
    elif "--status" in args or "--sync-status" in args:
        print_sync_status_report()
    else:
        ensure_database_exists()
        ensure_report_tables()
        populate_report_invoice_classification()
        print_sync_status_report()

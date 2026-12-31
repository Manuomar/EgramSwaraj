"""
Activity_master_with_vouchers_v2.py — Master Report + Voucher & Expenditure Columns
(Supports Zilla Panchayat, Block Panchayat, and Gram Panchayat Databases)
=================================================================================
Activity_master_with_vouchers_v2.py ka enhanced version jo dynamic schema detection
karta hai. Zilla Panchayat, Block Panchayat, aur Gram Panchayat sabhi databases pe
bina kisi error ke smooth chalta hai.

Key Features & Logic:
  - Dynamic Table Column Inspection: MySQL tables se sirf wo columns SELECT karta hai jo
    actually present hain (No "Unknown column" errors).
  - Multi-Level Geo Join & Robust Fallback:
      * Gram Panchayat: village_code -> district, block, village_panchayat
      * Block Panchayat: block_code -> district, block
      * Zilla Panchayat: district_code -> district
      * Fallback: Vouchers table & cleaned local_body_name mapping ensures 100% of rows
        have valid District names.
  - Scheme-wise Expenditure Pivot (5THSFC, XVFC, ASV, BPB, IRGSA, MGNREGA, NRLM, OWNFUND, RGSA, SBM, FFC, etc.)
  - Voucher Images (file_url) & Physical Progress Details
  - 1-to-1 Aligned Voucher & Expenditure Columns:
      * voucher_nos          -> unique voucher numbers
      * voucher_amounts      -> amount_in_rs per voucher (| sep)
      * month                -> month per voucher (| sep)
      * expenditure_amounts  -> expenditure amounts (| sep)
      * expenditure_status   -> expenditure statuses (| sep)
  - Safe xlsxwriter Export: Formatted headers (Blue for standard, Orange for voucher cols),
    Auto-filters, Freeze Panes, and Auto-adjusted Column Widths.

Output: data/Master_Voucher_Report_<dbname>_YYYYMMDD_HHMMSS.xlsx
"""

import os
import sys
from datetime import datetime
import mysql.connector
import pandas as pd
import numpy as np

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, CURRENT_DIR)
import config

DB_CONFIG = getattr(config, "DB_CONFIG")
OUTPUT_DIR = getattr(config, "OUTPUT_DIR", "data")
DB_NAME = DB_CONFIG.get("database", "egram_db")

OUTPUT_FILENAME = f"Master_Voucher_Report_{DB_NAME}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"

# Extra columns at end — orange header in Excel
VOUCHER_COLS = {"voucher_nos", "voucher_amounts", "month", "expenditure_amounts", "expenditure_status"}

TABLES = {
    "plan_report":       "approved_action_plan_report",
    "activity_details":  "view_activity_details_activity_details",
    "fund_allocation":   "view_activity_details_fund_allocation",
    "physical_progress": "view_activity_details_physical_progress_details",
    "vouchers":          "voucher_wise_summary_report",
    "expenditure":       "view_activity_details_expenditure_details",
}

# scheme_name -> abbreviation
SCHEME_PATTERNS = [
    ("5th State Finance Commission", "5THSFC"),
    ("State Finance Commission", "5THSFC"),
    ("XV Finance Commission", "XVFC"),
    ("15th Finance Commission", "XVFC"),
    ("Fourteen Finance Commission", "FFC"),
    ("14th Finance Commission", "FFC"),
    ("Antyeshti Sthalon Ka Vikas", "ASV"),
    ("Bahuddeshiye Panchayat Bhawan", "BPB"),
    ("Own Resource", "OWNFUND"),
    ("Swachh Bharat Mission", "SBM"),
    ("MGNREGA", "MGNREGA"),
    ("NRLM", "NRLM"),
    ("Rural Livelihood", "NRLM"),
    ("Intensified", "IRGSA"),
    ("IRGSA", "IRGSA"),
    ("Rashtriya Gram Swaraj", "RGSA"),
    ("RGSA", "RGSA"),
]


def _connect():
    conn = mysql.connector.connect(**DB_CONFIG)
    cursor = conn.cursor()
    cursor.execute("SET SESSION net_read_timeout  = 3600")
    cursor.execute("SET SESSION net_write_timeout = 3600")
    cursor.execute("SET SESSION wait_timeout      = 28800")
    cursor.close()
    return conn


def get_existing_columns(conn, table_name):
    """Get list of column names present in a MySQL table."""
    cursor = conn.cursor()
    try:
        cursor.execute(f"SHOW COLUMNS FROM `{table_name}`")
        return [row[0] for row in cursor.fetchall()]
    except Exception as e:
        print(f"[WARNING] Could not get columns for '{table_name}': {e}")
        return []
    finally:
        cursor.close()


def fetch_table(conn, table_name, columns=None, where_clause=None):
    """Fetch table from DB selecting only specified columns if available."""
    if columns:
        existing = get_existing_columns(conn, table_name)
        if existing:
            valid_cols = [c for c in columns if c in existing]
            col_clause = ", ".join([f"`{c}`" for c in valid_cols]) if valid_cols else "*"
        else:
            col_clause = "*"
    else:
        col_clause = "*"

    query = f"SELECT {col_clause} FROM `{table_name}`"
    if where_clause:
        query += f" WHERE {where_clause}"
    print(f"[INFO] Fetching '{table_name}' ({col_clause[:60]}...) ...")
    cursor = conn.cursor()
    cursor.execute(query)
    col_names = [d[0] for d in cursor.description]
    rows = cursor.fetchall()
    cursor.close()
    df = pd.DataFrame(rows, columns=col_names)
    print(f"  -> {len(df):,} rows, {len(df.columns)} columns")
    return df


def map_scheme_code(scheme_name_series):
    """scheme_name -> scheme_code (vectorized, str.contains based)."""
    s = scheme_name_series.fillna("")
    code = pd.Series("OTHER", index=s.index)
    for keyword, abbr in SCHEME_PATTERNS:
        mask = s.str.contains(keyword, case=False, regex=False) & (code == "OTHER")
        code[mask] = abbr
    return code


def fast_pipe_join(df, group_col, value_col, unique=False):
    """Fast vectorized groupby string join. Avoids slow Python loop/lambda."""
    if df.empty or group_col not in df.columns or value_col not in df.columns:
        return pd.DataFrame(columns=[group_col, value_col])
    
    df_temp = df[[group_col, value_col]].copy()
    df_temp[value_col] = df_temp[value_col].fillna("").astype(str).str.strip()
    df_temp = df_temp[df_temp[value_col] != ""]
    if unique:
        df_temp = df_temp.drop_duplicates(subset=[group_col, value_col])
    return (
        df_temp.groupby(group_col, sort=False)[value_col]
        .agg(" | ".join)
        .reset_index()
    )


def norm_code(series):
    return (
        series.astype(str)
        .str.strip()
        .str.replace(r"\.0$", "", regex=True)
    )


def norm_int_like(series):
    return pd.to_numeric(series, errors="coerce")


def build_master(conn):
    # Candidate columns per table for memory efficiency
    plan_report_candidates = ["village_code", "block_code", "district_code", "district", "block", "village_panchayat"]
    activity_details_candidates = [
        "activity_code", "village_code", "block_code", "district_code", "local_body_name", 
        "activity_name", "activity_description", "activity_type", "activity_status", 
        "asset_type", "asset_category", "asset_sub_category", "focus_area", "work_type", 
        "asset_unit_type", "asset_no_of_unit"
    ]
    fund_allocation_candidates = ["activity_code", "plan_type"]
    physical_progress_candidates = ["activity_code", "asset_name", "location_of_Asset", "work_stage", "work_stage_date"]
    vouchers_candidates = [
        "activity_code", "voucher_no", "amount_in_rs", "scheme_name", "voucher_date", 
        "file_url", "month", "district", "block", "village_panchayat", "village_code", 
        "block_code", "district_code"
    ]
    expenditure_candidates = ["activity_code", "voucher_no", "expenditure_amount", "status"]

    plan_report       = fetch_table(conn, TABLES["plan_report"],       columns=plan_report_candidates)
    activity_details  = fetch_table(conn, TABLES["activity_details"],  columns=activity_details_candidates)
    fund_allocation   = fetch_table(conn, TABLES["fund_allocation"],   columns=fund_allocation_candidates)
    physical_progress = fetch_table(conn, TABLES["physical_progress"], columns=physical_progress_candidates)
    vouchers          = fetch_table(conn, TABLES["vouchers"],          columns=vouchers_candidates)
    expenditure       = fetch_table(conn, TABLES["expenditure"],       columns=expenditure_candidates)

    print("[INFO] Normalizing & Merging in pandas...")

    # Normalize activity_code across all dataframes
    for df_tmp in [activity_details, fund_allocation, physical_progress, vouchers, expenditure]:
        if "activity_code" in df_tmp.columns:
            df_tmp["activity_code"] = norm_code(df_tmp["activity_code"])

    # ---- Geographic Mapping (GP / BP / ZP dynamic join) ----
    join_key = None
    if "village_code" in activity_details.columns and "village_code" in plan_report.columns:
        join_key = "village_code"
    elif "block_code" in activity_details.columns and "block_code" in plan_report.columns:
        join_key = "block_code"
    elif "district_code" in activity_details.columns and "district_code" in plan_report.columns:
        join_key = "district_code"

    if join_key:
        plan_report[join_key] = norm_int_like(plan_report[join_key])
        activity_details[join_key] = norm_int_like(activity_details[join_key])

        geo_cols = [c for c in ["district", "district_code", "block", "block_code", "village_panchayat", "village_code"] if c in plan_report.columns]
        village_geo = (
            plan_report
            .dropna(subset=[join_key])
            .drop_duplicates(subset=[join_key])[geo_cols]
        )
        master = activity_details.merge(village_geo, on=join_key, how="left")
    else:
        master = activity_details.copy()

    # ---- Robust Fallback for District & Geo Info from vouchers & local_body_name ----
    if not vouchers.empty and "district" in vouchers.columns and "activity_code" in vouchers.columns:
        v_geo = vouchers.dropna(subset=["activity_code", "district"]).copy()
        v_geo = v_geo[v_geo["district"].astype(str).str.strip() != ""].drop_duplicates(subset=["activity_code"])
        v_geo_cols = [c for c in ["activity_code", "district", "block", "village_panchayat"] if c in v_geo.columns]
        
        master = master.merge(v_geo[v_geo_cols], on="activity_code", how="left", suffixes=("", "_vchr"))
        for col in ["district", "block", "village_panchayat"]:
            v_col = f"{col}_vchr"
            if v_col in master.columns:
                if col in master.columns:
                    master[col] = master[col].fillna(master[v_col])
                else:
                    master[col] = master[v_col]
                master.drop(columns=[v_col], inplace=True)

    # Clean local_body_name (e.g. "Agra (109)" -> "Agra") as ultimate fallback for district
    if "local_body_name" in master.columns:
        clean_lb = master["local_body_name"].astype(str).str.replace(r"\s*\(\d+\)\s*$", "", regex=True).str.strip()
        if "district" in master.columns:
            master["district"] = master["district"].fillna(clean_lb)
        else:
            master["district"] = clean_lb

    # Ensure essential geo columns exist
    for g_col in ["district", "block", "village_panchayat"]:
        if g_col not in master.columns:
            master[g_col] = ""

    # ---- Plan (Main/Supplementary) from fund_allocation.plan_type ----
    if not fund_allocation.empty and "plan_type" in fund_allocation.columns:
        fa = fund_allocation.copy()
        fa["plan"] = np.where(
            fa["plan_type"].fillna("").str.startswith("Supplementary"), "Supplementary",
            np.where(fa["plan_type"].fillna("").str.startswith("Main"), "Main", fa["plan_type"])
        )
        activity_plan_type = fa.drop_duplicates(subset=["activity_code"])[["activity_code", "plan"]]
    else:
        activity_plan_type = pd.DataFrame(columns=["activity_code", "plan"])

    # ---- voucher_pivot: scheme-wise expenditure sums per activity_code ----
    all_scheme_cols = ["5THSFC", "XVFC", "ASV", "BPB", "IRGSA", "MGNREGA", "NRLM", "OWNFUND", "RGSA", "SBM", "FFC"]
    if not vouchers.empty and "amount_in_rs" in vouchers.columns and "scheme_name" in vouchers.columns:
        v = vouchers.copy()
        v["amount_in_rs"] = pd.to_numeric(v["amount_in_rs"], errors="coerce").fillna(0)
        v["scheme_code"] = map_scheme_code(v["scheme_name"])

        voucher_pivot = (
            v.pivot_table(index="activity_code", columns="scheme_code", values="amount_in_rs",
                           aggfunc="sum", fill_value=0)
            .reset_index()
        )
        for col in all_scheme_cols:
            if col not in voucher_pivot.columns:
                voucher_pivot[col] = 0
        voucher_pivot = voucher_pivot[["activity_code"] + all_scheme_cols]
        voucher_pivot.columns = ["activity_code"] + [f"{c}_total_expenditure" for c in all_scheme_cols]
        voucher_pivot["total_expenditure"] = voucher_pivot[
            [c for c in voucher_pivot.columns if c.endswith("_total_expenditure")]
        ].sum(axis=1)
    else:
        voucher_pivot = pd.DataFrame(columns=["activity_code"] + [f"{c}_total_expenditure" for c in all_scheme_cols] + ["total_expenditure"])

    # ---- voucher_images: distinct file_url per activity_code ----
    if not vouchers.empty and "file_url" in vouchers.columns:
        vi = vouchers.dropna(subset=["file_url"]).copy()
        vi = vi[vi["file_url"].astype(str).str.strip() != ""]
        if "voucher_date" in vi.columns:
            vi = vi.sort_values("voucher_date")
        voucher_images = fast_pipe_join(vi, "activity_code", "file_url", unique=True).rename(columns={"file_url": "image_url"})
    else:
        voucher_images = pd.DataFrame(columns=["activity_code", "image_url"])

    # ---- physical_agg: asset_name/location (first), asset_stage (joined) ----
    if not physical_progress.empty:
        pp = physical_progress.copy()
        if "work_stage_date" in pp.columns:
            pp = pp.sort_values("work_stage_date")
        
        loc_col = "location_of_Asset" if "location_of_Asset" in pp.columns else ("asset_name" if "asset_name" in pp.columns else None)
        
        if "asset_name" in pp.columns or loc_col:
            agg_dict = {}
            if "asset_name" in pp.columns:
                agg_dict["physical_asset_name"] = ("asset_name", "first")
            if loc_col:
                agg_dict["physical_location_of_asset"] = (loc_col, "first")
            
            phys_firsts = pp.groupby("activity_code", sort=False).agg(**agg_dict).reset_index()
        else:
            phys_firsts = pd.DataFrame(columns=["activity_code"])

        if "work_stage" in pp.columns:
            phys_stage = fast_pipe_join(pp, "activity_code", "work_stage", unique=False)
            phys_stage.rename(columns={"work_stage": "asset_stage"}, inplace=True)
            physical_agg = phys_firsts.merge(phys_stage, on="activity_code", how="left")
        else:
            physical_agg = phys_firsts
    else:
        physical_agg = pd.DataFrame(columns=["activity_code", "physical_asset_name", "physical_location_of_asset", "asset_stage"])

    # ---- voucher_agg — voucher_nos + voucher_amounts + month + expenditure_amounts + expenditure_status ----
    # Source: Primary vouchers taken from voucher_wise_summary_report,
    # and all corresponding expenditure amounts/statuses joined from view_activity_details_expenditure_details.
    
    if not vouchers.empty and "voucher_no" in vouchers.columns:
        v_temp = vouchers.copy()
        v_temp["voucher_no_str"] = v_temp["voucher_no"].fillna("").astype(str).str.strip()
        v_temp = v_temp[v_temp["voucher_no_str"] != ""]
        
        # Deduplicate primary vouchers per activity_code + voucher_no
        v_dedup = v_temp.drop_duplicates(subset=["activity_code", "voucher_no_str"]).copy()
        
        if not expenditure.empty and "voucher_no" in expenditure.columns:
            exp_temp = expenditure.copy()
            exp_temp["voucher_no_str"] = exp_temp["voucher_no"].fillna("").astype(str).str.strip()
            exp_temp["expenditure_amount"] = pd.to_numeric(exp_temp["expenditure_amount"], errors="coerce").fillna(0)
            exp_temp["exp_amt_str"] = exp_temp["expenditure_amount"].astype(str)
            exp_temp["status_str"] = exp_temp["status"].fillna("").astype(str).str.strip()
            
            # Group expenditure table per (activity_code, voucher_no_str)
            exp_agg = exp_temp.groupby(["activity_code", "voucher_no_str"], sort=False).agg(
                exp_amt_str=("exp_amt_str", lambda s: " | ".join(s[s != ""])),
                status_str=("status_str", lambda s: " | ".join(s[s != ""]))
            ).reset_index()
            
            v_exp_merged = v_dedup.merge(exp_agg, on=["activity_code", "voucher_no_str"], how="left")
        else:
            v_exp_merged = v_dedup.copy()
            v_exp_merged["exp_amt_str"] = ""
            v_exp_merged["status_str"] = ""

        v_exp_merged["vchr_amt_str"] = pd.to_numeric(v_exp_merged["amount_in_rs"], errors="coerce").fillna(0).astype(str) if "amount_in_rs" in v_exp_merged.columns else ""
        v_exp_merged["month_str"]    = v_exp_merged["month"].fillna("").astype(str).str.strip() if "month" in v_exp_merged.columns else ""
        v_exp_merged["exp_amt_str"]  = v_exp_merged["exp_amt_str"].fillna("")
        v_exp_merged["status_str"]   = v_exp_merged["status_str"].fillna("")
        
        voucher_agg = v_exp_merged.groupby("activity_code", sort=False).agg(
            voucher_nos        =("voucher_no_str", lambda s: " | ".join(s)),
            voucher_amounts    =("vchr_amt_str",   lambda s: " | ".join(s)),
            month              =("month_str",      lambda s: " | ".join(s)),
            expenditure_amounts=("exp_amt_str",    lambda s: " | ".join(s)),
            expenditure_status =("status_str",     lambda s: " | ".join(s)),
        ).reset_index()
    else:
        voucher_agg = pd.DataFrame(columns=["activity_code", "voucher_nos", "voucher_amounts", "month", "expenditure_amounts", "expenditure_status"])

    # ---- Final Merges ----
    master = master.merge(activity_plan_type, on="activity_code", how="left")
    master = master.merge(voucher_pivot,       on="activity_code", how="left")
    master = master.merge(physical_agg,        on="activity_code", how="left")
    master = master.merge(voucher_images,      on="activity_code", how="left")
    master = master.merge(voucher_agg,         on="activity_code", how="left")

    expenditure_cols = [c for c in master.columns if c.endswith("_total_expenditure")] + ["total_expenditure"]
    master[expenditure_cols] = master[expenditure_cols].fillna(0)

    # Order of columns
    desired_cols = [
        "district", "block", "village_panchayat", "local_body_name", "village_code", "block_code", "district_code",
        "asset_type", "asset_category", "asset_sub_category", "focus_area", "work_type", "plan",
        "5THSFC_total_expenditure", "XVFC_total_expenditure", "ASV_total_expenditure",
        "BPB_total_expenditure",    "IRGSA_total_expenditure", "MGNREGA_total_expenditure",
        "NRLM_total_expenditure",   "OWNFUND_total_expenditure", "RGSA_total_expenditure",
        "SBM_total_expenditure",    "FFC_total_expenditure", "total_expenditure",
        "activity_code", "activity_name", "activity_description", "activity_type", "activity_status",
        "asset_unit_type", "asset_no_of_unit",
        "physical_location_of_asset", "physical_asset_name", "asset_stage",
        "image_url",
        "voucher_nos", "voucher_amounts", "month", "expenditure_amounts", "expenditure_status",
    ]
    final_cols = [c for c in desired_cols if c in master.columns]
    master = master[final_cols]

    print(f"[INFO] Final merged rows: {len(master):,}")
    return master


def main():
    print("==================================================")
    print(f"  MASTER REPORT BUILDER — ZILLA / BLOCK / GRAM   ")
    print(f"  Target DB: '{DB_NAME}'                         ")
    print("==================================================")

    try:
        conn = _connect()
    except Exception as e:
        print(f"[ERROR] Database connection failed for DB '{DB_NAME}': {e}")
        return

    try:
        df = build_master(conn)
    except Exception as e:
        print(f"[ERROR] Failed to build master report: {e}")
        conn.close()
        raise
    finally:
        conn.close()

    if df.empty:
        print("[WARNING] No data returned. Exiting.")
        return

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    out_path = os.path.join(OUTPUT_DIR, OUTPUT_FILENAME)

    try:
        import xlsxwriter
        engine = "xlsxwriter"
    except ImportError:
        engine = "openpyxl"

    print(f"[INFO] Writing Excel file ({len(df):,} rows x {len(df.columns)} columns)...")

    if engine == "xlsxwriter":
        print("[INFO] Using xlsxwriter engine (standard mode)")
        engine_kwargs = {"options": {"strings_to_urls": False}}
        with pd.ExcelWriter(out_path, engine="xlsxwriter", engine_kwargs=engine_kwargs) as writer:
            df.to_excel(writer, sheet_name="Master_Report", index=False)
            workbook = writer.book
            worksheet = writer.sheets["Master_Report"]

            # Blue header (standard columns)
            header_format = workbook.add_format({
                "bold": True, "text_wrap": True,
                "valign": "vcenter", "align": "center",
                "fg_color": "#1F4E78", "font_color": "#FFFFFF",
                "font_name": "Segoe UI", "font_size": 11,
                "border": 1, "border_color": "#D9D9D9",
            })
            # Orange header (voucher/expenditure columns)
            vchr_format = workbook.add_format({
                "bold": True, "text_wrap": True,
                "valign": "vcenter", "align": "center",
                "fg_color": "#C55A11", "font_color": "#FFFFFF",
                "font_name": "Segoe UI", "font_size": 11,
                "border": 1, "border_color": "#D9D9D9",
            })

            worksheet.set_row(0, 30)

            # 1. Format custom headers on row 0
            for col_idx, col_name in enumerate(df.columns):
                fmt = vchr_format if col_name in VOUCHER_COLS else header_format
                worksheet.write(0, col_idx, col_name, fmt)

            # 2. Add Auto-Filter & Freeze Panes
            worksheet.autofilter(0, 0, len(df), len(df.columns) - 1)
            worksheet.freeze_panes(1, 0)

            # 3. Fast Column Widths calculation (sample first 2,000 rows)
            sample_df = df.head(2000)
            for i, col in enumerate(df.columns):
                max_len = max(
                    sample_df[col].astype(str).str.len().max() if not sample_df[col].empty else 0,
                    len(str(col))
                )
                width = min(max(max_len + 4, 12), 45)
                worksheet.set_column(i, i, width)

    elif engine == "openpyxl":
        print("[INFO] xlsxwriter not found, using openpyxl.")
        with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
            df.to_excel(writer, sheet_name="Master_Report", index=False)
            ws = writer.sheets["Master_Report"]
            from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
            from openpyxl.utils import get_column_letter

            hdr_font = Font(name="Segoe UI", size=11, bold=True, color="FFFFFF")
            hdr_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
            hdr_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
            thin_border = Border(
                left=Side(style="thin", color="D9D9D9"),
                right=Side(style="thin", color="D9D9D9"),
                top=Side(style="thin", color="D9D9D9"),
                bottom=Side(style="thin", color="D9D9D9")
            )

            ws.row_dimensions[1].height = 28

            for col_idx in range(1, len(df.columns) + 1):
                cell = ws.cell(row=1, column=col_idx)
                cell.font = hdr_font
                cell.fill = hdr_fill
                cell.alignment = hdr_align
                cell.border = thin_border

            ws.auto_filter.ref = ws.dimensions
            ws.freeze_panes = "A2"

            sample_df = df.head(2000)
            for i, col in enumerate(df.columns, start=1):
                max_len = max(
                    sample_df[col].astype(str).str.len().max() if not sample_df[col].empty else 0,
                    len(str(col))
                )
                width = min(max(max_len + 4, 12), 45)
                ws.column_dimensions[get_column_letter(i)].width = width

    print(f"\n[SUCCESS] Master report saved: {out_path}")
    print(f"[INFO] Total rows: {len(df):,} | Total columns: {len(df.columns)}")
    print("==================================================")
    print("                 EXPORT COMPLETE                   ")
    print("==================================================")


if __name__ == "__main__":
    main()

# Activity_with_fund.py — FUND ALLOCATION vs EXPENDITURE REPORT
# ---------------------------------------------------------------
# Tables:
#   view_activity_details_fund_allocation   -> fund allocation
#   view_activity_details_activity_details  -> activity metadata
#   voucher_wise_summary_report             -> actual expenditure
#
# Logic:
#   - 1 activity me multiple allocations -> | separator se join
#   - total_amount_allocated = sum(amount_allocated) per activity_code
#   - total_expenditure      = sum(amount_in_rs) per activity_code
#   - difference             = total_expenditure - total_amount_allocated
#
# Output Excel:
#   Sheet 1 - Fund_Allocation_Detail : flat (| joined) + difference
#   Sheet 2 - Pivot_Scheme_Allocated  : scheme-wise + expenditure + difference

import os
import sys
from datetime import datetime
import mysql.connector
import pandas as pd
import numpy as np

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, CURRENT_DIR)
import config

DB_CONFIG  = getattr(config, "DB_CONFIG")
OUTPUT_DIR = getattr(config, "OUTPUT_DIR", "data")
OUTPUT_FILENAME = ("Activity_Fund_Report_"
                   + datetime.now().strftime("%Y%m%d_%H%M%S")
                   + ".xlsx")

SCHEME_PATTERNS = [
    ("5th State Finance Commission", "5THSFC"),
    ("XV Finance Commission",         "XVFC"),
    ("Antyeshti Sthalon Ka Vikas",    "ASV"),
    ("Bahuddeshiye Panchayat Bhawan", "BPB"),
    ("Fourteen Finance Commission",   "FFC"),
    ("Own Resource",                  "OWNFUND"),
    ("Swachh Bharat Mission",         "SBM"),
    ("MGNREGA",                       "MGNREGA"),
    ("NRLM",                          "NRLM"),
    ("Rural Livelihood",              "NRLM"),
    ("Intensified",                   "IRGSA"),
    ("IRGSA",                         "IRGSA"),
    ("Rashtriya Gram Swaraj",         "RGSA"),
    ("RGSA",                          "RGSA"),
]

ALL_SCHEME_COLS = [
    "5THSFC", "XVFC", "ASV", "BPB", "IRGSA",
    "MGNREGA", "NRLM", "OWNFUND", "RGSA", "SBM", "FFC",
]


# =====================================================================
# HELPERS
# =====================================================================

def _connect():
    conn = mysql.connector.connect(**DB_CONFIG)
    cur = conn.cursor()
    cur.execute("SET SESSION net_read_timeout  = 3600")
    cur.execute("SET SESSION net_write_timeout = 3600")
    cur.execute("SET SESSION wait_timeout      = 28800")
    cur.close()
    return conn


def fetch_table(conn, table_name):
    """Single-pass full fetch — no OFFSET chunking."""
    print(f"[INFO] Fetching '{table_name}' ...")
    cur = conn.cursor()
    cur.execute(f"SELECT * FROM `{table_name}`")
    cols = [d[0] for d in cur.description]
    rows = cur.fetchall()
    cur.close()
    df = pd.DataFrame(rows, columns=cols)
    print(f"  -> {len(df):,} rows | {len(df.columns)} columns")
    return df


def norm_code(series):
    """activity_code normalize: strip + remove trailing .0"""
    return (series.astype(str)
            .str.strip()
            .str.replace(r"\.0$", "", regex=True))


def pipe_join_unique(series):
    """Unique non-null values ko ' | ' se join karo."""
    vals = series.dropna().astype(str).str.strip()
    vals = vals[vals != ""].unique().tolist()
    return " | ".join(vals) if vals else ""


def map_scheme_code(s_series):
    """scheme_name -> scheme_code (vectorized)."""
    s    = s_series.fillna("")
    code = pd.Series("OTHER", index=s.index)
    for kw, abbr in SCHEME_PATTERNS:
        mask = s.str.contains(kw, case=False, regex=False) & (code == "OTHER")
        code[mask] = abbr
    return code


# =====================================================================
# BUILD REPORT
# =====================================================================

def build_report(conn):
    """
    Activity_build_master.py ka poora master result + fund allocation detail.

    All 6 tables fetch:
      - approved_action_plan_report        -> village_geo (district/block/village)
      - view_activity_details_activity_details -> activity metadata
      - view_activity_details_fund_allocation  -> fund allocation (| join + sum)
      - view_activity_details_physical_progress_details -> physical progress
      - voucher_wise_summary_report        -> expenditure pivot
      - m_actionsoft_photo_uploaded_report  -> lat/lon + actionsoft images

    Extra columns added on top of master:
      plan_code, plan_type, plan_status, scheme, scheme_component  (| joined)
      amount_allocated  (| joined raw amounts per allocation)
      total_amount_allocated  (numeric sum)
      difference  = total_expenditure - total_amount_allocated
    """
    # 1. Fetch all 6 tables
    plan_report       = fetch_table(conn, "approved_action_plan_report")
    activity_details  = fetch_table(conn, "view_activity_details_activity_details")
    fund_allocation   = fetch_table(conn, "view_activity_details_fund_allocation")
    physical_progress = fetch_table(conn, "view_activity_details_physical_progress_details")
    vouchers          = fetch_table(conn, "voucher_wise_summary_report")
    photo_uploads     = fetch_table(conn, "m_actionsoft_photo_uploaded_report")

    print("[INFO] Merging in pandas ...")

    # 2. Normalize activity_code across all tables
    activity_details["activity_code"]  = norm_code(activity_details["activity_code"])
    fund_allocation["activity_code"]   = norm_code(fund_allocation["activity_code"])
    physical_progress["activity_code"] = norm_code(physical_progress["activity_code"])
    vouchers["activity_code"]          = norm_code(vouchers["activity_code"])
    photo_uploads["activity_code"]     = norm_code(photo_uploads["activity_code"])

    # village_code normalize
    def norm_int_like(series):
        return pd.to_numeric(series, errors="coerce")

    plan_report["village_code"]      = norm_int_like(plan_report["village_code"])
    activity_details["village_code"] = norm_int_like(activity_details["village_code"])

    # ---- village_geo: village_code -> district/block/village_panchayat ----
    village_geo = (
        plan_report
        .dropna(subset=["village_code"])
        .drop_duplicates(subset=["village_code"])[["village_code", "district", "block", "village_panchayat"]]
    )

    # ---- plan (Main/Supplementary) from fund_allocation.plan_type ----
    fa = fund_allocation.copy()
    fa["plan"] = np.where(
        fa["plan_type"].fillna("").str.startswith("Supplementary"), "Supplementary",
        np.where(fa["plan_type"].fillna("").str.startswith("Main"), "Main", fa["plan_type"])
    )
    activity_plan_type = fa.drop_duplicates(subset=["activity_code"])[["activity_code", "plan"]]

    # ---- voucher_pivot: scheme-wise expenditure sums per activity_code ----
    v = vouchers.copy()
    v["amount_in_rs"] = pd.to_numeric(v["amount_in_rs"], errors="coerce").fillna(0)
    v["scheme_code"]  = map_scheme_code(v["scheme_name"])

    voucher_pivot = (
        v.pivot_table(index="activity_code", columns="scheme_code", values="amount_in_rs",
                       aggfunc="sum", fill_value=0)
        .reset_index()
    )
    for col in ALL_SCHEME_COLS:
        if col not in voucher_pivot.columns:
            voucher_pivot[col] = 0
    voucher_pivot = voucher_pivot[["activity_code"] + ALL_SCHEME_COLS]
    voucher_pivot.columns = ["activity_code"] + [f"{c}_total_expenditure" for c in ALL_SCHEME_COLS]
    voucher_pivot["total_expenditure"] = voucher_pivot[
        [c for c in voucher_pivot.columns if c.endswith("_total_expenditure")]
    ].sum(axis=1)

    # ---- voucher_images: distinct file_url per activity_code ----
    vi = v.dropna(subset=["file_url"])
    vi = vi[vi["file_url"] != ""]
    vi = vi.sort_values("voucher_date")
    voucher_images = (
        vi.groupby("activity_code")["file_url"]
        .apply(lambda s: " | ".join(dict.fromkeys(s)))
        .reset_index()
        .rename(columns={"file_url": "image_url"})
    )

    # ---- physical_agg: asset_name/location (first), asset_stage (joined) ----
    pp = physical_progress.sort_values("work_stage_date")
    physical_agg = pp.groupby("activity_code").agg(
        physical_asset_name=("asset_name", "first"),
        physical_location_of_asset=("location_of_Asset", "first"),
        asset_stage=("work_stage", lambda s: " | ".join(s.dropna().astype(str))),
    ).reset_index()

    # ---- photo_agg: lat/lon + actionsoft images ----
    pu = photo_uploads.copy()
    pu["latitude"]  = pd.to_numeric(pu["latitude"], errors="coerce")
    pu["longitude"] = pd.to_numeric(pu["longitude"], errors="coerce")
    pu["uploaded_date_parsed"] = pd.to_datetime(pu["uploaded_date"], errors="coerce")
    pu = pu.sort_values("uploaded_date_parsed")

    photo_agg = pu.groupby("activity_code").agg(
        latitude=("latitude", "first"),
        longitude=("longitude", "first"),
    ).reset_index()

    pu_img = pu.dropna(subset=["image_url"])
    pu_img = pu_img[pu_img["image_url"] != ""]
    actionsoft_images = (
        pu_img.groupby("activity_code")["image_url"]
        .apply(lambda s: " | ".join(dict.fromkeys(s)))
        .reset_index()
        .rename(columns={"image_url": "actionsoft_image_url"})
    )
    photo_agg = photo_agg.merge(actionsoft_images, on="activity_code", how="left")

    # ---- fund allocation agg: | join multi-rows + sum ----
    # OPTIMIZED: single-allocation activities (majority) skip expensive
    # pipe_join — only multi-allocation activities do string join.
    print("[INFO] Aggregating fund allocations (| separator) ...")
    fund_allocation["amount_allocated"] = pd.to_numeric(
        fund_allocation["amount_allocated"], errors="coerce"
    ).fillna(0)

    _join_cols = ["plan_code", "plan_type", "plan_status", "scheme", "scheme_component"]

    # Count allocations per activity
    _grp_sz = fund_allocation.groupby("activity_code", sort=False).size()
    _single_acts = _grp_sz[_grp_sz == 1].index
    _multi_acts  = _grp_sz[_grp_sz > 1].index
    print(f"  -> single-alloc: {len(_single_acts):,} | multi-alloc: {len(_multi_acts):,}")

    # --- Single-allocation: just take the row as-is (fast) ---
    fa_singles = fund_allocation[fund_allocation["activity_code"].isin(_single_acts)].copy()
    fa_singles["fund_amount_allocated"] = fa_singles["amount_allocated"].astype(str)
    fa_singles["total_amount_allocated"] = fa_singles["amount_allocated"]
    for c in _join_cols:
        fa_singles[f"fund_{c}"] = fa_singles[c].astype(str).str.strip()
    fa_singles = fa_singles[["activity_code"] + [f"fund_{c}" for c in _join_cols]
                            + ["fund_amount_allocated", "total_amount_allocated"]]

    # --- Multi-allocation: expensive join (small subset) ---
    fa_multis_raw = fund_allocation[fund_allocation["activity_code"].isin(_multi_acts)]
    if len(fa_multis_raw) > 0:
        fa_multis = (
            fa_multis_raw.groupby("activity_code", sort=False)
            .agg(
                fund_plan_code         =("plan_code",        pipe_join_unique),
                fund_plan_type         =("plan_type",        pipe_join_unique),
                fund_plan_status       =("plan_status",      pipe_join_unique),
                fund_scheme            =("scheme",           pipe_join_unique),
                fund_scheme_component  =("scheme_component", pipe_join_unique),
                fund_amount_allocated  =("amount_allocated",
                                       lambda s: " | ".join(s.astype(str).tolist())),
                total_amount_allocated=("amount_allocated", "sum"),
            )
            .reset_index()
        )
        fund_agg = pd.concat([fa_singles, fa_multis], ignore_index=True)
    else:
        fund_agg = fa_singles

    # ---- MASTER MERGE (same as Activity_build_master.py) ----
    master = activity_details.merge(village_geo, on="village_code", how="left")
    master = master.merge(activity_plan_type, on="activity_code", how="left")
    master = master.merge(voucher_pivot, on="activity_code", how="left")
    master = master.merge(physical_agg, on="activity_code", how="left")
    master = master.merge(voucher_images, on="activity_code", how="left")
    master = master.merge(photo_agg, on="activity_code", how="left")

    # ---- ADD fund allocation columns ----
    master = master.merge(fund_agg, on="activity_code", how="left")

    expenditure_cols = [c for c in master.columns if c.endswith("_total_expenditure")] + ["total_expenditure"]
    master[expenditure_cols] = master[expenditure_cols].fillna(0)
    master["total_amount_allocated"] = master["total_amount_allocated"].fillna(0)

    # Cast to float (DB may return decimal.Decimal which can't subtract with float)
    for _ec in expenditure_cols:
        master[_ec] = master[_ec].astype(float)
    master["total_amount_allocated"] = master["total_amount_allocated"].astype(float)

    # difference = total_amount_allocated - total_expenditure
    diff_col = "difference\n(Total Allocated - Total Expenditure)"
    master[diff_col] = master["total_amount_allocated"] - master["total_expenditure"]

    # ---- Sheet 1: Final column order ----
    final_cols = [
        "district", "block", "village_panchayat", "village_code",
        "asset_type", "asset_category", "asset_sub_category", "focus_area", "work_type", "plan",
        # Fund allocation (| joined)
        "fund_plan_code", "fund_plan_type", "fund_plan_status",
        "fund_scheme", "fund_scheme_component", "fund_amount_allocated",
        "total_amount_allocated",
        # Expenditure
        "5THSFC_total_expenditure", "XVFC_total_expenditure", "ASV_total_expenditure",
        "BPB_total_expenditure", "IRGSA_total_expenditure", "MGNREGA_total_expenditure",
        "NRLM_total_expenditure", "OWNFUND_total_expenditure", "RGSA_total_expenditure",
        "SBM_total_expenditure", "FFC_total_expenditure", "total_expenditure",
        # Difference
        diff_col,
        # Activity details
        "activity_code", "activity_name", "activity_description", "activity_type", "activity_status",
        "asset_unit_type", "asset_no_of_unit",
        "physical_location_of_asset", "physical_asset_name", "asset_stage",
        "latitude", "longitude", "image_url", "actionsoft_image_url",
    ]
    final_cols = [c for c in final_cols if c in master.columns]
    sheet1 = master[final_cols].copy()
    print(f"[INFO] Sheet 1 (Master_With_Fund): {len(sheet1):,} rows")

    return sheet1


# =====================================================================
# EXCEL WRITER WITH FORMATTING
# =====================================================================

def _styled_sheet(writer, df, sheet_name, engine, wb=None):
    """Write df to Excel sheet — minimal formatting for speed."""
    df.to_excel(writer, sheet_name=sheet_name, index=False)

    if engine == "xlsxwriter":
        ws  = writer.sheets[sheet_name]
        hdr = wb.add_format({
            "bold": True, "text_wrap": True, "valign": "vcenter",
            "align": "center", "fg_color": "#1F4E78", "font_color": "#FFFFFF",
            "font_name": "Segoe UI", "font_size": 10,
        })
        ws.set_row(0, 30)
        for ci, cn in enumerate(df.columns):
            ws.write(0, ci, cn, hdr)
        ws.autofilter(0, 0, len(df), len(df.columns) - 1)
        ws.freeze_panes(1, 0)

    elif engine == "openpyxl":
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter
        ws   = writer.sheets[sheet_name]
        hf   = Font(name="Segoe UI", size=10, bold=True, color="FFFFFF")
        hfil = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
        ha   = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.row_dimensions[1].height = 30
        for ci in range(1, len(df.columns) + 1):
            c = ws.cell(row=1, column=ci)
            c.font = hf; c.fill = hfil; c.alignment = ha
        ws.auto_filter.ref = ws.dimensions
        ws.freeze_panes = "A2"


# =====================================================================
# MAIN
# =====================================================================

def main():
    print("=" * 60)
    print("  ACTIVITY FUND ALLOCATION vs EXPENDITURE REPORT")
    print("=" * 60)

    try:
        conn = _connect()
        print("[OK] Database connected.")
    except Exception as e:
        print(f"[ERROR] DB connection failed: {e}")
        return

    try:
        s1 = build_report(conn)
    except Exception as e:
        conn.close()
        raise
    finally:
        conn.close()

    if s1.empty:
        print("[WARNING] No data returned. Exiting.")
        return

    os.makedirs(os.path.join(CURRENT_DIR, OUTPUT_DIR), exist_ok=True)
    out_path = os.path.join(CURRENT_DIR, OUTPUT_DIR, OUTPUT_FILENAME)

    try:
        import xlsxwriter
        engine = "xlsxwriter"
        engine_kwargs = {"options": {"strings_to_urls": False}}
        print("[INFO] Using xlsxwriter engine (fast mode)")
    except ImportError:
        engine = "openpyxl"
        engine_kwargs = None
        print("[INFO] xlsxwriter not found, using openpyxl.")

    writer_kwargs = {"engine": engine}
    if engine_kwargs:
        writer_kwargs["engine_kwargs"] = engine_kwargs

    wb_ref = None
    with pd.ExcelWriter(out_path, **writer_kwargs) as writer:
        if engine == "xlsxwriter":
            wb_ref = writer.book
        _styled_sheet(writer, s1, "Master_With_Fund", engine, wb_ref)

    print(f"\n[SUCCESS] Report saved: {out_path}")
    print(f"  Sheet 1 - Master_With_Fund        : {len(s1):,} rows")
    print("=" * 60)
    print("               EXPORT COMPLETE")
    print("=" * 60)


if __name__ == "__main__":
    main()
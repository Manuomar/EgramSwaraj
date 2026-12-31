# """
#  ISME MSOFT WALI IMAGES NHI AATI HAI

# build_master_report.py — MERGED MASTER REPORT EXPORTER (FAST, pandas-based)
# =============================================================================
# approved_action_plan_report + view_activity_details_activity_details +
# view_activity_details_fund_allocation + view_activity_details_physical_progress_details +
# voucher_wise_summary_report -- sabko merge karke EK flat master excel (single sheet,
# NO pivot) banata hai.

# SPEED FIX vs pehli version: pehle poora multi-CTE SQL query LIMIT/OFFSET se
# chunk-by-chunk RE-RUN ho raha tha (har chunk ke liye MySQL dobara saara join+
# aggregation karta tha -> bahut slow). Ab har table SIRF EK BAAR fetch hota hai
# (ek plain "SELECT * FROM table"), aur join/groupby/pivot sab pandas me (RAM me,
# vectorized) hota hai — bilkul formatting.py wale pattern jaisa.

# config.py wahi use hota hai jo db_export_tool.py use karta hai.
# """

# import os
# import sys
# from datetime import datetime
# import mysql.connector
# import pandas as pd
# import numpy as np

# CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
# sys.path.insert(0, CURRENT_DIR)
# import config

# DB_CONFIG = getattr(config, "DB_CONFIG")
# OUTPUT_DIR = getattr(config, "OUTPUT_DIR", "data")

# OUTPUT_FILENAME = f"Master_Report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"

# TABLES = {
#     "plan_report": "approved_action_plan_report",
#     "activity_details": "view_activity_details_activity_details",
#     "fund_allocation": "view_activity_details_fund_allocation",
#     "physical_progress": "view_activity_details_physical_progress_details",
#     "vouchers": "voucher_wise_summary_report",
# }

# # scheme_name -> abbreviation. Naya scheme mile to yahan add karo.
# SCHEME_PATTERNS = [
#     ("5th State Finance Commission", "5THSFC"),
#     ("XV Finance Commission", "XVFC"),
#     ("Antyeshti Sthalon Ka Vikas", "ASV"),
#     ("Bahuddeshiye Panchayat Bhawan", "BPB"),
#     ("Fourteen Finance Commission", "FFC"),
#     ("Own Resource", "OWNFUND"),
#     ("Swachh Bharat Mission", "SBM"),
#     ("MGNREGA", "MGNREGA"),
#     ("NRLM", "NRLM"),
#     ("Rural Livelihood", "NRLM"),
#     ("Intensified", "IRGSA"),  # "Intensified ... RGSA"
#     ("IRGSA", "IRGSA"),
#     ("Rashtriya Gram Swaraj", "RGSA"),
#     ("RGSA", "RGSA"),
# ]


# def _connect():
#     conn = mysql.connector.connect(**DB_CONFIG)
#     cursor = conn.cursor()
#     cursor.execute("SET SESSION net_read_timeout  = 3600")
#     cursor.execute("SET SESSION net_write_timeout = 3600")
#     cursor.execute("SET SESSION wait_timeout      = 28800")
#     cursor.close()
#     return conn


# def fetch_table(conn, table_name):
#     """Ek hi query me poora table fetch karta hai -- koi OFFSET nahi."""
#     print(f"[INFO] Fetching '{table_name}' ...")
#     cursor = conn.cursor()
#     cursor.execute(f"SELECT * FROM {table_name}")
#     columns = [d[0] for d in cursor.description]
#     rows = cursor.fetchall()
#     cursor.close()
#     df = pd.DataFrame(rows, columns=columns)
#     print(f"  -> {len(df):,} rows, {len(df.columns)} columns")
#     return df


# def map_scheme_code(scheme_name_series):
#     """scheme_name -> scheme_code (vectorized, str.contains based)."""
#     s = scheme_name_series.fillna("")
#     code = pd.Series("OTHER", index=s.index)
#     # baad wale patterns pehle apply honge to specific hone chahiye (order matters,
#     # isliye reverse loop taaki generic ones baad me overwrite na karein)
#     for keyword, abbr in SCHEME_PATTERNS:
#         mask = s.str.contains(keyword, case=False, regex=False) & (code == "OTHER")
#         code[mask] = abbr
#     return code


# def build_master(conn):
#     plan_report = fetch_table(conn, TABLES["plan_report"])
#     activity_details = fetch_table(conn, TABLES["activity_details"])
#     fund_allocation = fetch_table(conn, TABLES["fund_allocation"])
#     physical_progress = fetch_table(conn, TABLES["physical_progress"])
#     vouchers = fetch_table(conn, TABLES["vouchers"])

#     print("[INFO] Merging in pandas...")

#     # activity_code kuch tables me int hai, kuch me text (VARCHAR) -- merge se
#     # pehle sabko string me normalize karo, warna pandas merge error dega.
#     def norm_code(series):
#         return (
#             series.astype(str)
#             .str.strip()
#             .str.replace(r"\.0$", "", regex=True)  # "123.0" -> "123" agar float aaya ho
#         )

#     activity_details["activity_code"] = norm_code(activity_details["activity_code"])
#     fund_allocation["activity_code"] = norm_code(fund_allocation["activity_code"])
#     physical_progress["activity_code"] = norm_code(physical_progress["activity_code"])
#     vouchers["activity_code"] = norm_code(vouchers["activity_code"])

#     # village_code bhi isi tarah normalize (plan_report vs activity_details me type mismatch ho sakta hai)
#     def norm_int_like(series):
#         return pd.to_numeric(series, errors="coerce")

#     plan_report["village_code"] = norm_int_like(plan_report["village_code"])
#     activity_details["village_code"] = norm_int_like(activity_details["village_code"])

#     # ---- village_geo: village_code -> district/block/village_panchayat (1:1) ----
#     village_geo = (
#         plan_report
#         .dropna(subset=["village_code"])
#         .drop_duplicates(subset=["village_code"])[["village_code", "district", "block", "village_panchayat"]]
#     )

#     # ---- plan (Main/Supplementary) from fund_allocation.plan_type ----
#     fa = fund_allocation.copy()
#     fa["plan"] = np.where(
#         fa["plan_type"].fillna("").str.startswith("Supplementary"), "Supplementary",
#         np.where(fa["plan_type"].fillna("").str.startswith("Main"), "Main", fa["plan_type"])
#     )
#     activity_plan_type = fa.drop_duplicates(subset=["activity_code"])[["activity_code", "plan"]]

#     # ---- voucher_pivot: scheme-wise expenditure sums per activity_code ----
#     v = vouchers.copy()
#     v["amount_in_rs"] = pd.to_numeric(v["amount_in_rs"], errors="coerce").fillna(0)
#     v["scheme_code"] = map_scheme_code(v["scheme_name"])

#     voucher_pivot = (
#         v.pivot_table(index="activity_code", columns="scheme_code", values="amount_in_rs",
#                        aggfunc="sum", fill_value=0)
#         .reset_index()
#     )
#     all_scheme_cols = ["5THSFC", "XVFC", "ASV", "BPB", "IRGSA", "MGNREGA", "NRLM", "OWNFUND", "RGSA", "SBM", "FFC"]
#     for col in all_scheme_cols:
#         if col not in voucher_pivot.columns:
#             voucher_pivot[col] = 0
#     voucher_pivot = voucher_pivot[["activity_code"] + all_scheme_cols]
#     voucher_pivot.columns = ["activity_code"] + [f"{c}_total_expenditure" for c in all_scheme_cols]
#     voucher_pivot["total_expenditure"] = voucher_pivot[
#         [c for c in voucher_pivot.columns if c.endswith("_total_expenditure")]
#     ].sum(axis=1)

#     # ---- voucher_images: distinct file_url per activity_code, date order ----
#     vi = v.dropna(subset=["file_url"])
#     vi = vi[vi["file_url"] != ""]
#     vi = vi.sort_values("voucher_date")
#     voucher_images = (
#         vi.groupby("activity_code")["file_url"]
#         .apply(lambda s: " | ".join(dict.fromkeys(s)))  # order-preserving de-dupe
#         .reset_index()
#         .rename(columns={"file_url": "image_url"})
#     )

#     # ---- physical_agg: asset_name/location (first), asset_stage (joined) ----
#     pp = physical_progress.sort_values("work_stage_date")
#     physical_agg = pp.groupby("activity_code").agg(
#         physical_asset_name=("asset_name", "first"),
#         physical_location_of_asset=("location_of_Asset", "first"),
#         asset_stage=("work_stage", lambda s: " | ".join(s.dropna().astype(str))),
#     ).reset_index()

#     # ---- final merge ----
#     master = activity_details.merge(village_geo, on="village_code", how="left")
#     master = master.merge(activity_plan_type, on="activity_code", how="left")
#     master = master.merge(voucher_pivot, on="activity_code", how="left")
#     master = master.merge(physical_agg, on="activity_code", how="left")
#     master = master.merge(voucher_images, on="activity_code", how="left")

#     expenditure_cols = [c for c in master.columns if c.endswith("_total_expenditure")] + ["total_expenditure"]
#     master[expenditure_cols] = master[expenditure_cols].fillna(0)

#     final_cols = [
#         "district", "block", "village_panchayat", "village_code",
#         "asset_type", "asset_category", "asset_sub_category", "focus_area", "work_type", "plan",
#         "5THSFC_total_expenditure", "XVFC_total_expenditure", "ASV_total_expenditure",
#         "BPB_total_expenditure", "IRGSA_total_expenditure", "MGNREGA_total_expenditure",
#         "NRLM_total_expenditure", "OWNFUND_total_expenditure", "RGSA_total_expenditure",
#         "SBM_total_expenditure", "FFC_total_expenditure", "total_expenditure",
#         "activity_code", "activity_name", "activity_description", "activity_type", "activity_status",
#         "asset_unit_type", "asset_no_of_unit",
#         "physical_location_of_asset", "physical_asset_name", "asset_stage", "image_url",
#     ]
#     final_cols = [c for c in final_cols if c in master.columns]
#     master = master[final_cols]

#     print(f"[INFO] Final merged rows: {len(master):,}")
#     return master


# def main():
#     print("==================================================")
#     print("     MASTER REPORT BUILDER (Fast, Merged, No Pivot) ")
#     print("==================================================")

#     try:
#         conn = _connect()
#     except Exception as e:
#         print(f"[ERROR] Database connection failed: {e}")
#         return

#     try:
#         df = build_master(conn)
#     except Exception as e:
#         print(f"[ERROR] Failed to build master report: {e}")
#         conn.close()
#         raise
#     finally:
#         conn.close()

#     if df.empty:
#         print("[WARNING] No data returned. Exiting.")
#         return

#     os.makedirs(OUTPUT_DIR, exist_ok=True)
#     out_path = os.path.join(OUTPUT_DIR, OUTPUT_FILENAME)

#     try:
#         import xlsxwriter
#         engine = "xlsxwriter"
#         engine_kwargs = {"options": {"strings_to_urls": False}}
#         print("[INFO] Using xlsxwriter engine (fast mode)")
#     except ImportError:
#         engine = "openpyxl"
#         engine_kwargs = None
#         print("[INFO] xlsxwriter not found, using openpyxl (slow). "
#               "Speed ke liye: pip install xlsxwriter")

#     writer_kwargs = {"engine": engine}
#     if engine_kwargs:
#         writer_kwargs["engine_kwargs"] = engine_kwargs

#     with pd.ExcelWriter(out_path, **writer_kwargs) as writer:
#         df.to_excel(writer, sheet_name="Master_Report", index=False)

#         if engine == "xlsxwriter":
#             workbook = writer.book
#             worksheet = writer.sheets["Master_Report"]

#             # Header style: Professional Dark Blue fill, Bold White text, centered
#             header_format = workbook.add_format({
#                 "bold": True,
#                 "text_wrap": True,
#                 "valign": "vcenter",
#                 "align": "center",
#                 "fg_color": "#1F4E78",
#                 "font_color": "#FFFFFF",
#                 "font_name": "Segoe UI",
#                 "font_size": 11,
#                 "border": 1,
#                 "border_color": "#D9D9D9",
#             })

#             # Set header row height
#             worksheet.set_row(0, 28)

#             # Write custom header format
#             for col_idx, col_name in enumerate(df.columns):
#                 worksheet.write(0, col_idx, col_name, header_format)

#             # Add Auto-Filter to all columns
#             worksheet.autofilter(0, 0, len(df), len(df.columns) - 1)

#             # Freeze header row
#             worksheet.freeze_panes(1, 0)

#             # Auto-adjust column widths
#             for i, col in enumerate(df.columns):
#                 max_len = max(
#                     df[col].astype(str).str.len().max() if not df[col].empty else 0,
#                     len(str(col))
#                 )
#                 width = min(max(max_len + 4, 12), 45)
#                 worksheet.set_column(i, i, width)

#         elif engine == "openpyxl":
#             ws = writer.sheets["Master_Report"]
#             from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
#             from openpyxl.utils import get_column_letter

#             hdr_font = Font(name="Segoe UI", size=11, bold=True, color="FFFFFF")
#             hdr_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
#             hdr_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
#             thin_border = Border(
#                 left=Side(style="thin", color="D9D9D9"),
#                 right=Side(style="thin", color="D9D9D9"),
#                 top=Side(style="thin", color="D9D9D9"),
#                 bottom=Side(style="thin", color="D9D9D9")
#             )

#             ws.row_dimensions[1].height = 28

#             for col_idx in range(1, len(df.columns) + 1):
#                 cell = ws.cell(row=1, column=col_idx)
#                 cell.font = hdr_font
#                 cell.fill = hdr_fill
#                 cell.alignment = hdr_align
#                 cell.border = thin_border

#             ws.auto_filter.ref = ws.dimensions
#             ws.freeze_panes = "A2"

#             for i, col in enumerate(df.columns, start=1):
#                 max_len = max(
#                     df[col].astype(str).str.len().max() if not df[col].empty else 0,
#                     len(str(col))
#                 )
#                 width = min(max(max_len + 4, 12), 45)
#                 ws.column_dimensions[get_column_letter(i)].width = width

#     print(f"\n[SUCCESS] Master report saved: {out_path}")
#     print(f"[INFO] Total rows: {len(df):,} | Total columns: {len(df.columns)}")
#     print("==================================================")
#     print("                 EXPORT COMPLETE                   ")
#     print("==================================================")


# if __name__ == "__main__":
#     main()



"""
build_master_report.py — MERGED MASTER REPORT EXPORTER (FAST, pandas-based)
=============================================================================
approved_action_plan_report + view_activity_details_activity_details +
view_activity_details_fund_allocation + view_activity_details_physical_progress_details +
voucher_wise_summary_report + m_actionsoft_photo_uploaded_report -- sabko merge
karke EK flat master excel (single sheet, NO pivot) banata hai.

SPEED FIX vs pehli version: pehle poora multi-CTE SQL query LIMIT/OFFSET se
chunk-by-chunk RE-RUN ho raha tha (har chunk ke liye MySQL dobara saara join+
aggregation karta tha -> bahut slow). Ab har table SIRF EK BAAR fetch hota hai
(ek plain "SELECT * FROM table"), aur join/groupby/pivot sab pandas me (RAM me,
vectorized) hota hai — bilkul formatting.py wale pattern jaisa.

config.py wahi use hota hai jo db_export_tool.py use karta hai.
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

OUTPUT_FILENAME = f"Master_Report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"

TABLES = {
    "plan_report": "approved_action_plan_report",
    "activity_details": "view_activity_details_activity_details",
    "fund_allocation": "view_activity_details_fund_allocation",
    "physical_progress": "view_activity_details_physical_progress_details",
    "vouchers": "voucher_wise_summary_report",
    "photo_uploads": "m_actionsoft_photo_uploaded_report",
}

# scheme_name -> abbreviation. Naya scheme mile to yahan add karo.
SCHEME_PATTERNS = [
    ("5th State Finance Commission", "5THSFC"),
    ("XV Finance Commission", "XVFC"),
    ("Antyeshti Sthalon Ka Vikas", "ASV"),
    ("Bahuddeshiye Panchayat Bhawan", "BPB"),
    ("Fourteen Finance Commission", "FFC"),
    ("Own Resource", "OWNFUND"),
    ("Swachh Bharat Mission", "SBM"),
    ("MGNREGA", "MGNREGA"),
    ("NRLM", "NRLM"),
    ("Rural Livelihood", "NRLM"),
    ("Intensified", "IRGSA"),  # "Intensified ... RGSA"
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


def fetch_table(conn, table_name):
    """Ek hi query me poora table fetch karta hai -- koi OFFSET nahi."""
    print(f"[INFO] Fetching '{table_name}' ...")
    cursor = conn.cursor()
    cursor.execute(f"SELECT * FROM {table_name}")
    columns = [d[0] for d in cursor.description]
    rows = cursor.fetchall()
    cursor.close()
    df = pd.DataFrame(rows, columns=columns)
    print(f"  -> {len(df):,} rows, {len(df.columns)} columns")
    return df


def map_scheme_code(scheme_name_series):
    """scheme_name -> scheme_code (vectorized, str.contains based)."""
    s = scheme_name_series.fillna("")
    code = pd.Series("OTHER", index=s.index)
    # baad wale patterns pehle apply honge to specific hone chahiye (order matters,
    # isliye reverse loop taaki generic ones baad me overwrite na karein)
    for keyword, abbr in SCHEME_PATTERNS:
        mask = s.str.contains(keyword, case=False, regex=False) & (code == "OTHER")
        code[mask] = abbr
    return code


def build_master(conn):
    plan_report = fetch_table(conn, TABLES["plan_report"])
    activity_details = fetch_table(conn, TABLES["activity_details"])
    fund_allocation = fetch_table(conn, TABLES["fund_allocation"])
    physical_progress = fetch_table(conn, TABLES["physical_progress"])
    vouchers = fetch_table(conn, TABLES["vouchers"])
    photo_uploads = fetch_table(conn, TABLES["photo_uploads"])

    print("[INFO] Merging in pandas...")

    # activity_code kuch tables me int hai, kuch me text (VARCHAR) -- merge se
    # pehle sabko string me normalize karo, warna pandas merge error dega.
    def norm_code(series):
        return (
            series.astype(str)
            .str.strip()
            .str.replace(r"\.0$", "", regex=True)  # "123.0" -> "123" agar float aaya ho
        )

    activity_details["activity_code"] = norm_code(activity_details["activity_code"])
    fund_allocation["activity_code"] = norm_code(fund_allocation["activity_code"])
    physical_progress["activity_code"] = norm_code(physical_progress["activity_code"])
    vouchers["activity_code"] = norm_code(vouchers["activity_code"])
    photo_uploads["activity_code"] = norm_code(photo_uploads["activity_code"])

    # village_code bhi isi tarah normalize (plan_report vs activity_details me type mismatch ho sakta hai)
    def norm_int_like(series):
        return pd.to_numeric(series, errors="coerce")

    plan_report["village_code"] = norm_int_like(plan_report["village_code"])
    activity_details["village_code"] = norm_int_like(activity_details["village_code"])

    # ---- village_geo: village_code -> district/block/village_panchayat (1:1) ----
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
    v["scheme_code"] = map_scheme_code(v["scheme_name"])

    voucher_pivot = (
        v.pivot_table(index="activity_code", columns="scheme_code", values="amount_in_rs",
                       aggfunc="sum", fill_value=0)
        .reset_index()
    )
    all_scheme_cols = ["5THSFC", "XVFC", "ASV", "BPB", "IRGSA", "MGNREGA", "NRLM", "OWNFUND", "RGSA", "SBM", "FFC"]
    for col in all_scheme_cols:
        if col not in voucher_pivot.columns:
            voucher_pivot[col] = 0
    voucher_pivot = voucher_pivot[["activity_code"] + all_scheme_cols]
    voucher_pivot.columns = ["activity_code"] + [f"{c}_total_expenditure" for c in all_scheme_cols]
    voucher_pivot["total_expenditure"] = voucher_pivot[
        [c for c in voucher_pivot.columns if c.endswith("_total_expenditure")]
    ].sum(axis=1)

    # ---- voucher_images: distinct file_url per activity_code, date order ----
    vi = v.dropna(subset=["file_url"])
    vi = vi[vi["file_url"] != ""]
    vi = vi.sort_values("voucher_date")
    voucher_images = (
        vi.groupby("activity_code")["file_url"]
        .apply(lambda s: " | ".join(dict.fromkeys(s)))  # order-preserving de-dupe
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

    # ---- photo_agg: m_actionsoft_photo_uploaded_report se latitude/longitude
    # (pehla non-null value per activity_code) + distinct image_url list ----
    pu = photo_uploads.copy()
    pu["latitude"] = pd.to_numeric(pu["latitude"], errors="coerce")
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
        .apply(lambda s: " | ".join(dict.fromkeys(s)))  # order-preserving de-dupe
        .reset_index()
        .rename(columns={"image_url": "actionsoft_image_url"})
    )
    photo_agg = photo_agg.merge(actionsoft_images, on="activity_code", how="left")

    # ---- final merge ----
    master = activity_details.merge(village_geo, on="village_code", how="left")
    master = master.merge(activity_plan_type, on="activity_code", how="left")
    master = master.merge(voucher_pivot, on="activity_code", how="left")
    master = master.merge(physical_agg, on="activity_code", how="left")
    master = master.merge(voucher_images, on="activity_code", how="left")
    master = master.merge(photo_agg, on="activity_code", how="left")

    expenditure_cols = [c for c in master.columns if c.endswith("_total_expenditure")] + ["total_expenditure"]
    master[expenditure_cols] = master[expenditure_cols].fillna(0)

    final_cols = [
        "district", "block", "village_panchayat", "village_code",
        "asset_type", "asset_category", "asset_sub_category", "focus_area", "work_type", "plan",
        "5THSFC_total_expenditure", "XVFC_total_expenditure", "ASV_total_expenditure",
        "BPB_total_expenditure", "IRGSA_total_expenditure", "MGNREGA_total_expenditure",
        "NRLM_total_expenditure", "OWNFUND_total_expenditure", "RGSA_total_expenditure",
        "SBM_total_expenditure", "FFC_total_expenditure", "total_expenditure",
        "activity_code", "activity_name", "activity_description", "activity_type", "activity_status",
        "asset_unit_type", "asset_no_of_unit",
        "physical_location_of_asset", "physical_asset_name", "asset_stage",
        "latitude", "longitude", "image_url", "actionsoft_image_url",
    ]
    final_cols = [c for c in final_cols if c in master.columns]
    master = master[final_cols]

    print(f"[INFO] Final merged rows: {len(master):,}")
    return master


def main():
    print("==================================================")
    print("     MASTER REPORT BUILDER (Fast, Merged, No Pivot) ")
    print("==================================================")

    try:
        conn = _connect()
    except Exception as e:
        print(f"[ERROR] Database connection failed: {e}")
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
        engine_kwargs = {"options": {"strings_to_urls": False}}
        print("[INFO] Using xlsxwriter engine (fast mode)")
    except ImportError:
        engine = "openpyxl"
        engine_kwargs = None
        print("[INFO] xlsxwriter not found, using openpyxl (slow). "
              "Speed ke liye: pip install xlsxwriter")

    writer_kwargs = {"engine": engine}
    if engine_kwargs:
        writer_kwargs["engine_kwargs"] = engine_kwargs

    with pd.ExcelWriter(out_path, **writer_kwargs) as writer:
        df.to_excel(writer, sheet_name="Master_Report", index=False)

        if engine == "xlsxwriter":
            workbook = writer.book
            worksheet = writer.sheets["Master_Report"]

            # Header style: Professional Dark Blue fill, Bold White text, centered
            header_format = workbook.add_format({
                "bold": True,
                "text_wrap": True,
                "valign": "vcenter",
                "align": "center",
                "fg_color": "#1F4E78",
                "font_color": "#FFFFFF",
                "font_name": "Segoe UI",
                "font_size": 11,
                "border": 1,
                "border_color": "#D9D9D9",
            })

            # Set header row height
            worksheet.set_row(0, 28)

            # Write custom header format
            for col_idx, col_name in enumerate(df.columns):
                worksheet.write(0, col_idx, col_name, header_format)

            # Add Auto-Filter to all columns
            worksheet.autofilter(0, 0, len(df), len(df.columns) - 1)

            # Freeze header row
            worksheet.freeze_panes(1, 0)

            # Auto-adjust column widths
            for i, col in enumerate(df.columns):
                max_len = max(
                    df[col].astype(str).str.len().max() if not df[col].empty else 0,
                    len(str(col))
                )
                width = min(max(max_len + 4, 12), 45)
                worksheet.set_column(i, i, width)

        elif engine == "openpyxl":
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

            for i, col in enumerate(df.columns, start=1):
                max_len = max(
                    df[col].astype(str).str.len().max() if not df[col].empty else 0,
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
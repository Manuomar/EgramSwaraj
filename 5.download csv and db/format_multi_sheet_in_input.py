"""
formatting.py  (FAST version — optimized for 10-15+ lakh rows)
----------------------
Converts a raw eGramSwaraj "All_Tables_Export_<District>_<timestamp>.xlsx" file
(exported from MySQL, containing voucher_wise_summary_report,
voucher_wise_summary_report_pay(ment), and image_classification_results sheets)
into a single formatted report workbook:

TARGET_TABLE = [
    "voucher_wise_summary_report",
    "voucher_wise_summary_report_payment",
    "image_classification_results",
] 


  - Sheet1, Sheet2…: full voucher data + classification + vendor_name /
                     vendor_amount / vendor_mode columns, colored header,
                     autofilter, frozen header row.
                     If data exceeds ROWS_PER_SHEET rows, it is automatically
                     split across Sheet1 -> Sheet2 -> Sheet3 ...
  - Summary       : classification-wise summary + district+block-wise pivot
                     table (placed as the first sheet)

WHAT CHANGED FOR SPEED (15 lakh+ rows):
  1. Reading   : uses python-calamine engine if installed (Rust-based, ~5-10x
                 faster than openpyxl for reading big .xlsx files). Falls back
                 to openpyxl in read_only mode (still faster than default).
  2. Vendor join: replaced the row-by-row `.apply(agg_group)` (which builds a
                 pandas Series per group -> very slow at scale) with pandas
                 named-aggregation (`.agg(col=(src, func))`), and computes the
                 sanity-check sum directly via numeric groupby instead of
                 re-parsing the joined "12 | 34 | 56" strings back to floats.
  3. Writing   : replaced openpyxl's `ws.append()` (slow, builds a big Python
                 object tree in memory) with xlsxwriter via pandas' fast
                 to_excel() path for the bulk data, and raw xlsxwriter calls
                 for the Summary sheet. xlsxwriter writes rows straight out,
                 which is dramatically faster and lighter on RAM for
                 lakhs of rows.
  4. URLs      : strings_to_urls is disabled so URL columns (vendor bill /
                 voucher links) are written as plain text - avoids Excel's
                 65,530-hyperlinks-per-sheet limit and the resulting warnings.

Speed tip: `pip install python-calamine xlsxwriter --break-system-packages`
           gives you the fastest possible read + write path.

USAGE:
    format_multi_sheet_in_input.py <input_file.xlsx> [output_file.xlsx]

If output_file is omitted, it is saved as "<input_file>_formatted.xlsx"
in the same folder.

Requires: pandas, xlsxwriter (mandatory for writing), openpyxl (for reading)
          optional: python-calamine (much faster reading)
"""

import sys
import os
import re
import pandas as pd

try:
    import xlsxwriter  # noqa: F401
except ImportError:
    print("[ERROR] xlsxwriter is required for fast writing.")
    print("        Install with: pip install xlsxwriter --break-system-packages")
    sys.exit(1)

FONT_NAME = "Arial"

# --------------------------------------------------------------------------
# USER CONFIG
# --------------------------------------------------------------------------
ROWS_PER_SHEET = 10_00_000  # Excel hard limit is 10,48,576 rows/sheet incl. header

# --------------------------------------------------------------------------
# Fast Excel reading
# --------------------------------------------------------------------------
def _open_excel(path):
    """Open the workbook with the fastest available reader engine."""
    try:
        import python_calamine  # noqa: F401
        print("[INFO] Using python-calamine engine (fastest read mode)")
        return pd.ExcelFile(path, engine="calamine")
    except ImportError:
        pass

    try:
        print("[INFO] python-calamine not installed - using openpyxl (read_only mode)")
        print("       For faster reads: pip install python-calamine --break-system-packages")
        return pd.ExcelFile(path, engine="openpyxl", engine_kwargs={"read_only": True})
    except TypeError:
        # older pandas versions don't support engine_kwargs on ExcelFile
        return pd.ExcelFile(path, engine="openpyxl")


# --------------------------------------------------------------------------
# Helpers: robust multi-sheet-split detection
# --------------------------------------------------------------------------
def _natural_part_key(name):
    m = re.search(r"_(\d+)$", name)
    return int(m.group(1)) if m else 0


def _sheet_columns(xls, name):
    try:
        return set(c.lower() for c in pd.read_excel(xls, sheet_name=name, nrows=0).columns)
    except Exception:
        return set()


def _classify_sheet(name, cols):
    name_lower = name.lower()
    if "vwsr_sno" in cols and "mode" in cols:
        if "pay" in name_lower:
            return "pay"
    if "classification" in cols or ("voucher_sno" in cols and "confidence" in cols):
        if "image" in name_lower or "icr" in name_lower:
            return "icr"
    if "sno" in cols and "vwsr_sno" not in cols and "classification" not in cols:
        if "voucher_wise_summary_report" in name_lower and "pay" not in name_lower:
            return "vwsr"
    return None


def load_combined_table(xls, table_key, label):
    matches = []
    for name in xls.sheet_names:
        cols = _sheet_columns(xls, name)
        if _classify_sheet(name, cols) == table_key:
            matches.append(name)

    if not matches:
        return None, []

    matches.sort(key=_natural_part_key)
    frames = []
    for name in matches:
        part = pd.read_excel(xls, sheet_name=name)
        frames.append(part)
        print(f"  - Loaded '{name}' ({label}): {len(part):,} rows")

    combined = pd.concat(frames, ignore_index=True) if len(frames) > 1 else frames[0]
    if len(frames) > 1:
        print(f"  - Combined {len(frames)} sheets into one '{label}' table: {len(combined):,} rows total")
    return combined, matches


def build_base_data(input_file):
    """Join voucher_wise_summary_report + image_classification_results
    + voucher_wise_summary_report_pay(ment) into one dataframe."""

    xls = _open_excel(input_file)

    vwsr, _ = load_combined_table(xls, "vwsr", "voucher_wise_summary_report")
    if vwsr is None:
        raise ValueError("Could not find a 'voucher_wise_summary_report' sheet in this file.")

    icr, _ = load_combined_table(xls, "icr", "image_classification_results")
    pay, _ = load_combined_table(xls, "pay", "voucher_wise_summary_report_pay(ment)")

    # ---- 1. Join classification data ----
    if icr is not None:
        if "voucher_sno" in icr.columns and "sno" in vwsr.columns:
            merged = vwsr.merge(
                icr[["voucher_sno", "classification", "confidence"]],
                left_on="sno", right_on="voucher_sno", how="left"
            ).drop(columns=["voucher_sno"])
        elif "voucher_details_url" in icr.columns and "voucher_details_url" in vwsr.columns:
            merged = vwsr.merge(
                icr[["voucher_details_url", "classification", "confidence"]],
                on="voucher_details_url", how="left"
            )
        elif "file_url" in icr.columns and "file_url" in vwsr.columns:
            merged = vwsr.merge(
                icr[["file_url", "classification", "confidence"]],
                on="file_url", how="left"
            )
        else:
            print("  ! WARNING: could not find a reliable key to join classification data. Skipping.")
            merged = vwsr.copy()
    else:
        print("  ! No classification sheet found — classification/confidence columns will be blank.")
        merged = vwsr.copy()
        merged["classification"] = None
        merged["confidence"] = None

    # ========== CHECK 1: Row count integrity after ICR join ==========
    # vwsr aur icr me same number of rows hone chahiye.
    # Agar join ke baad rows badh gayi (>vwsr rows), iska matlab ICR me duplicate
    # voucher_sno hain — ek voucher ko 2 classifications mil gayi (WRONG!)
    if icr is not None and "sno" in vwsr.columns and "voucher_sno" in (icr.columns if icr is not None else []):
        icr_dups = icr["voucher_sno"].duplicated().sum()
        if icr_dups > 0:
            print(f"  [WARN] CHECK 1 FAIL: image_classification_results me {icr_dups} duplicate voucher_sno hain!")
            print(f"      Matlab kuch vouchers ko 2+ classifications assign hain. Yeh galat hai!")
            # Print first 10 duplicate entries for tracking
            dup_snos = icr[icr["voucher_sno"].duplicated(keep=False)].sort_values("voucher_sno")
            show_cols = [c for c in ["voucher_sno", "classification", "confidence", "district", "file_url"] if c in dup_snos.columns]
            print(f"      Duplicate entries (first 10 of {len(dup_snos)}):\n{dup_snos[show_cols].head(10).to_string(index=False)}")
        else:
            print(f"  [PASS] CHECK 1 PASS: ICR me koi duplicate voucher_sno nahi - 1 voucher = 1 classification")

        rows_before = len(vwsr)
        rows_after_icr = len(merged)
        if rows_after_icr != rows_before:
            extra = rows_after_icr - rows_before
            print(f"  [WARN] CHECK 1b FAIL: Join ke baad row count badal gaya! "
                  f"Before={rows_before:,}, After={rows_after_icr:,} (+{extra:,} extra rows)")
            # Find which sno values caused the duplication
            dup_in_merged = merged[merged.duplicated(subset=["sno"], keep=False)].sort_values("sno")
            show_cols2 = [c for c in ["sno", "district", "voucher_no", "classification"] if c in dup_in_merged.columns]
            print(f"      Duplicate rows in merged output (first 10):\n{dup_in_merged[show_cols2].head(10).to_string(index=False)}")
        else:
            print(f"  [PASS] CHECK 1b PASS: Row count stable after ICR join: {rows_after_icr:,} rows")

    # ---- 2. Join vendor pay details (VECTORIZED - fast even for lakhs of rows) ----
    if pay is not None:
        key_col = "voucher_details_url" if "voucher_details_url" in vwsr.columns else "sno"
        sno_to_key = vwsr.set_index("sno")[key_col]
        pay = pay.copy()
        pay[key_col] = pay["vwsr_sno"].map(sno_to_key)

        # ========== CHECK 2: Orphaned payment rows ==========
        # Agar kisi pay row ka vwsr_sno kisi voucher se match nahi karta,
        # toh wo payment "kisi ka nahi" ho jaata — data loss ka signal
        orphaned_payments = pay[key_col].isna().sum()
        if orphaned_payments > 0:
            print(f"  [WARN] CHECK 2 FAIL: {orphaned_payments:,} payment row(s) ka koi matching voucher nahi mila!")
            print(f"      In payments ka data output me show nahi hoga. DB me invalid vwsr_sno ho sakta hai.")
            # Print orphaned payment rows for tracking
            orphan_rows = pay[pay[key_col].isna()]
            show_cols3 = [c for c in ["sno", "vwsr_sno", "name", "mode", "amount", "details"] if c in orphan_rows.columns]
            print(f"      Orphaned payment rows (first 10 of {len(orphan_rows)}):\n{orphan_rows[show_cols3].head(10).to_string(index=False)}")
        else:
            print(f"  [PASS] CHECK 2 PASS: Sab {len(pay):,} payment rows kisi voucher se linked hain (no orphans)")

        pay["name"] = pay["name"].fillna("").astype(str)
        pay["mode"] = pay["mode"].fillna("").astype(str)
        pay["amount"] = pay["amount"].fillna(0)
        pay["amount_str"] = pay["amount"].map("{:,.2f}".format)

        pay_sorted = pay.sort_values("sno")

        # Named aggregation - avoids the slow row-by-row .apply(func_returning_Series)
        grouped = (
            pay_sorted.groupby(key_col, sort=False)
            .agg(
                vendor_name=("name", " | ".join),
                vendor_amount=("amount_str", " | ".join),
                vendor_amount_sum=("amount", "sum"),
                vendor_mode=("mode", " | ".join),
            )
            .reset_index()
        )

        rows_before_vendor = len(merged)
        merged = merged.merge(grouped, on=key_col, how="left")

        # ========== CHECK 3: Row count after vendor join ==========
        rows_after_vendor = len(merged)
        if rows_after_vendor != rows_before_vendor:
            extra3 = rows_after_vendor - rows_before_vendor
            print(f"  [WARN] CHECK 3 FAIL: Vendor join ke baad rows badh gayi! "
                  f"Before={rows_before_vendor:,}, After={rows_after_vendor:,} (+{extra3:,} extra rows)")
            # Find which key_col values in grouped appear more than once (shouldn't happen after groupby)
            dup_keys = grouped[grouped[key_col].duplicated(keep=False)]
            print(f"      Duplicate key_col ('{key_col}') values in vendor grouped table (first 5):")
            print(dup_keys[[key_col, "vendor_name", "vendor_amount"]].head(5).to_string(index=False))
        else:
            print(f"  [PASS] CHECK 3 PASS: Row count stable after vendor join: {rows_after_vendor:,} rows")

        # sanity check - uses the numeric sum computed above, no string re-parsing needed
        # Tolerance of 0.05 used (instead of round(1)) to avoid false positives from
        # floating-point precision artifacts when pandas reads DECIMAL values from Excel
        if "amount_in_rs" in merged.columns:
            mismatches = (
                (merged["vendor_amount_sum"].fillna(0) - merged["amount_in_rs"]).abs() > 0.05
            ).sum()
            if mismatches == 0:
                print(f"  [PASS] CHECK 4 PASS: Vendor-amount sanity - all {len(merged):,} rows match exactly (tolerance +/- Rs. 0.05)")
            else:
                print(f"  [WARN] CHECK 4 WARN: {mismatches} voucher(s) ka payment sum, voucher amount se match nahi karta")
                # Show ALL mismatched rows for full tracking
                bad_mask = (merged["vendor_amount_sum"].fillna(0) - merged["amount_in_rs"]).abs() > 0.05
                bad_cols = [c for c in ["sno", "district", "block", "village", "voucher_no", "amount_in_rs", "vendor_amount_sum", "vendor_name"] if c in merged.columns]
                bad_df = merged[bad_mask][bad_cols].copy()
                bad_df["difference_rs"] = (merged[bad_mask]["vendor_amount_sum"].fillna(0) - merged[bad_mask]["amount_in_rs"]).round(2)
                print(f"      All {mismatches} mismatch row(s):")
                print(bad_df.to_string(index=False))

        merged = merged.drop(columns=["vendor_amount_sum"])

        # ========== CHECK 5: Spot-check — random 5 rows ==========
        # Verify ki merged row me jo vendor_name hai, woh payment table se sahi
        # join hua hai (correct voucher ka payment show ho raha hai)
        import random
        spot_rows = merged.dropna(subset=["vendor_name"]).sample(min(5, len(merged)), random_state=42)
        spot_ok = 0
        spot_fail = 0
        for _, row in spot_rows.iterrows():
            key_val = row[key_col]
            expected_pay = pay[pay[key_col] == key_val]
            if expected_pay.empty:
                spot_fail += 1
                continue
            # Vendor name jo merged me hai woh payment table ke names ka subset hona chahiye
            merged_names = set(str(row["vendor_name"]).split(" | "))
            actual_names = set(expected_pay["name"].fillna("").astype(str).tolist())
            if merged_names == actual_names:
                spot_ok += 1
            else:
                spot_fail += 1
                print(f"  [WARN] SPOT CHECK FAIL for key={key_val[:40] if isinstance(key_val, str) else key_val}:")
                print(f"      Expected vendor(s): {actual_names}")
                print(f"      Got in merged:      {merged_names}")
        print(f"  [PASS] CHECK 5 SPOT TEST: {spot_ok}/5 sampled rows have correct vendor linkage"
              + (f" | {spot_fail} failures!" if spot_fail > 0 else " - all correct!"))

    else:
        print("  ! No pay-details sheet found — vendor_name/vendor_amount/vendor_mode will be blank.")
        merged["vendor_name"] = None
        merged["vendor_amount"] = None
        merged["vendor_mode"] = None

    # ---- 3. Reorder: put vendor_* columns right after amount_in_rs ----
    cols = list(merged.columns)
    for c in ["vendor_name", "vendor_amount", "vendor_mode"]:
        if c in cols:
            cols.remove(c)
    if "amount_in_rs" in cols:
        idx = cols.index("amount_in_rs") + 1
    else:
        idx = len(cols)
    new_order = cols[:idx] + ["vendor_name", "vendor_amount", "vendor_mode"] + cols[idx:]
    merged = merged[[c for c in new_order if c in merged.columns]]

    # ---- 4. Drop unwanted tracking/flag columns ----
    drop_cols = [
        "activity_details_fetched", "expenditure_details_fetched", "image_classified",
    ]
    merged = merged.drop(columns=[c for c in drop_cols if c in merged.columns])

    # ---- 5. Group rows by district (like using a filter) ----
    if "district" in merged.columns:
        merged = merged.sort_values(by="district", kind="stable")

    # ---- 6. Regenerate 'sno' as our own clean serial number ----
    merged = merged.reset_index(drop=True)
    if "sno" in merged.columns:
        merged["sno"] = range(1, len(merged) + 1)

    return merged


# --------------------------------------------------------------------------
# Formatting (xlsxwriter)
# --------------------------------------------------------------------------
def build_formats(workbook):
    f = {}
    f["title"] = workbook.add_format({
        "font_name": FONT_NAME, "font_size": 16, "bold": True, "font_color": "#FFFFFF",
        "bg_color": "#1F4E78", "align": "center", "valign": "vcenter",
    })
    f["subtitle"] = workbook.add_format({
        "font_name": FONT_NAME, "font_size": 10, "italic": True, "font_color": "#595959",
        "align": "center", "valign": "vcenter",
    })
    f["section"] = workbook.add_format({
        "font_name": FONT_NAME, "font_size": 12, "bold": True, "font_color": "#FFFFFF",
        "bg_color": "#2E75B6", "align": "left", "valign": "vcenter",
    })
    f["hdr"] = workbook.add_format({
        "font_name": FONT_NAME, "font_size": 10, "bold": True, "font_color": "#FFFFFF",
        "bg_color": "#4472C4", "align": "center", "valign": "vcenter",
        "border": 1, "border_color": "#BFBFBF",
    })
    f["data_hdr"] = workbook.add_format({
        "font_name": FONT_NAME, "font_size": 10, "bold": True, "font_color": "#FFFFFF",
        "bg_color": "#1F4E78", "align": "center", "valign": "vcenter", "text_wrap": True,
    })
    f["total"] = workbook.add_format({
        "font_name": FONT_NAME, "font_size": 10, "bold": True, "bg_color": "#D9E1F2",
        "border": 1, "border_color": "#BFBFBF",
    })
    f["total_center"] = workbook.add_format({
        "font_name": FONT_NAME, "font_size": 10, "bold": True, "bg_color": "#D9E1F2",
        "align": "center", "border": 1, "border_color": "#BFBFBF",
    })
    f["total_pct"] = workbook.add_format({
        "font_name": FONT_NAME, "font_size": 10, "bold": True, "bg_color": "#D9E1F2",
        "align": "center", "border": 1, "border_color": "#BFBFBF", "num_format": "0.0%",
    })
    f["normal"] = workbook.add_format({
        "font_name": FONT_NAME, "font_size": 10, "border": 1, "border_color": "#BFBFBF",
    })
    f["normal_center"] = workbook.add_format({
        "font_name": FONT_NAME, "font_size": 10, "align": "center",
        "border": 1, "border_color": "#BFBFBF",
    })
    f["normal_pct"] = workbook.add_format({
        "font_name": FONT_NAME, "font_size": 10, "align": "center",
        "border": 1, "border_color": "#BFBFBF", "num_format": "0.0%",
    })
    return f


WIDE_COLS = {
    "particulars": 30, "vendor_name": 28, "vendor_amount": 20,
    "activity_name": 22, "scheme_name": 20, "account_head": 18,
    "voucher_details_url": 20, "file_url": 20, "village": 16,
}
DEFAULT_WIDTH = 14


def write_data_sheets(writer, df):
    """Write df into one or more sheets (Sheet1, Sheet2, …), auto-splitting
    if it exceeds ROWS_PER_SHEET rows. Uses pandas' fast to_excel() for the
    bulk data (header written separately so we can style it)."""

    total_rows = len(df)
    num_sheets = max(1, -(-total_rows // ROWS_PER_SHEET))  # ceiling division

    if num_sheets > 1:
        print(f"  [INFO] {total_rows:,} rows detected — data will be split across "
              f"{num_sheets} sheets ({ROWS_PER_SHEET:,} rows each)")

    formats = writer._egram_formats  # stashed on writer in main()
    header_format = formats["data_hdr"]

    for sheet_num in range(1, num_sheets + 1):
        start = (sheet_num - 1) * ROWS_PER_SHEET
        end = min(start + ROWS_PER_SHEET, total_rows)
        chunk = df.iloc[start:end]

        sheet_name = f"Sheet{sheet_num}"

        # Fast bulk write of data (no header yet - we write our own styled one)
        chunk.to_excel(writer, sheet_name=sheet_name, index=False, header=False, startrow=1)
        ws = writer.sheets[sheet_name]

        # Styled header row
        ws.write_row(0, 0, list(chunk.columns), header_format)

        last_row = len(chunk)  # row 0 = header, data occupies rows 1..last_row
        last_col = len(chunk.columns) - 1
        ws.autofilter(0, 0, last_row, last_col)
        ws.freeze_panes(1, 0)

        for i, col_name in enumerate(chunk.columns):
            ws.set_column(i, i, WIDE_COLS.get(col_name, DEFAULT_WIDTH))

        row_info = f"rows {start + 1:,} - {end:,}" if num_sheets > 1 else f"{total_rows:,} rows"
        print(f"  - '{sheet_name}' written: {row_info}")


def build_summary_sheet(writer, df, formats):
    workbook = writer.book
    # Created before the data sheets in main(), so this becomes the first tab.
    ws = workbook.add_worksheet("Summary")
    writer.sheets["Summary"] = ws
    ws.activate()

    f = formats
    total_cols_span = 7  # A:H merge width used below

    ws.merge_range(0, 0, 0, total_cols_span,
                    "eGramSwaraj Payment Voucher — Classification Summary Report", f["title"])
    ws.set_row(0, 28)

    districts = sorted(df["district"].dropna().unique().tolist()) if "district" in df.columns else []
    if len(districts) == 0:
        district_label = "N/A"
    elif len(districts) == 1:
        district_label = districts[0]
    elif len(districts) <= 4:
        district_label = ", ".join(districts)
    else:
        district_label = f"{len(districts)} Districts"
    total_blocks = df["block"].nunique() if "block" in df.columns else 0
    total_villages = df["village"].nunique() if "village" in df.columns else 0

    subtitle = (
        f"District(s): {district_label}  |  Blocks: {total_blocks}  |  Villages: {total_villages}  |  "
        f"Total Vouchers: {len(df):,}  |  Generated: {pd.Timestamp.now().strftime('%d-%b-%Y')}"
    )
    ws.merge_range(1, 0, 1, total_cols_span, subtitle, f["subtitle"])
    ws.set_row(1, 18)

    row = 3  # 0-indexed (Excel row 4)

    # ---- Section 1: classification summary ----
    ws.merge_range(row, 0, row, 3, "1. Classification-wise Summary", f["section"])
    ws.set_row(row, 20)
    row += 1

    headers = ["Classification", "Count", "% of Total", "Avg. Confidence (%)"]
    ws.write_row(row, 0, headers, f["hdr"])
    row += 1

    class_summary = (
        df.groupby("classification", dropna=False)
        .agg(Count=("classification", "size"), AvgConf=("confidence", "mean"))
        .reset_index()
        .sort_values("Count", ascending=False)
    )
    class_summary["classification"] = class_summary["classification"].fillna("Unclassified")
    grand_total = int(class_summary["Count"].sum())

    for _, r in class_summary.iterrows():
        avg_conf = round(r["AvgConf"], 2) if pd.notna(r["AvgConf"]) else 0
        pct = (r["Count"] / grand_total) if grand_total else 0
        ws.write(row, 0, r["classification"], f["normal"])
        ws.write_number(row, 1, int(r["Count"]), f["normal_center"])
        ws.write_number(row, 2, pct, f["normal_pct"])
        ws.write_number(row, 3, avg_conf, f["normal_center"])
        row += 1

    avg_conf_overall = round(class_summary["AvgConf"].mean(), 2) if len(class_summary) else 0
    ws.write(row, 0, "Total", f["total"])
    ws.write_number(row, 1, grand_total, f["total_center"])
    ws.write_number(row, 2, 1.0, f["total_pct"])
    ws.write_number(row, 3, avg_conf_overall if pd.notna(avg_conf_overall) else 0, f["total_center"])
    row += 3

    class_order_full = list(class_summary["classification"])

    # ---- Section 2: District-wise Summary (only when multiple districts) ----
    has_district = "district" in df.columns
    districts_present = sorted(df["district"].dropna().unique().tolist()) if has_district else []
    multi_district = len(districts_present) > 1

    if multi_district:
        ws.merge_range(row, 0, row, 3, "2. District-wise Summary", f["section"])
        ws.set_row(row, 20)
        row += 1

        df_dist = df.copy()
        df_dist["classification"] = df_dist["classification"].fillna("Unclassified")

        dist_pivot = pd.pivot_table(
            df_dist, index="district", columns="classification",
            values=df_dist.columns[0], aggfunc="count", fill_value=0
        )
        class_order_d = [c for c in class_order_full if c in dist_pivot.columns]
        dist_pivot = dist_pivot[class_order_d]
        dist_pivot["Total"] = dist_pivot.sum(axis=1)
        dist_pivot = dist_pivot.sort_index()

        dist_headers = ["District"] + class_order_d + ["Total"]
        ws.write_row(row, 0, dist_headers, f["hdr"])
        row += 1

        totals = [0] * (len(class_order_d) + 1)
        for dist_name, r in dist_pivot.iterrows():
            ws.write(row, 0, dist_name, f["normal"])
            row_total = 0
            for j, cls in enumerate(class_order_d):
                val = int(r[cls])
                ws.write_number(row, 1 + j, val, f["normal_center"])
                row_total += val
                totals[j] += val
            ws.write_number(row, 1 + len(class_order_d), row_total, f["total_center"])
            totals[-1] += row_total
            row += 1

        ws.write(row, 0, "Total", f["total"])
        for j, tot in enumerate(totals):
            ws.write_number(row, 1 + j, tot, f["total_center"])
        row += 3

    # ---- Section 3: District + Block-wise pivot ----
    has_block = "block" in df.columns

    if has_block:
        section_num = "3" if multi_district else "2"
        title2 = (f"{section_num}. District & Block-wise Classification Breakdown"
                   if has_district else f"{section_num}. Block-wise Classification Breakdown")
        ws.merge_range(row, 0, row, 3, title2, f["section"])
        ws.set_row(row, 20)
        row += 1

        df_pivot = df.copy()
        df_pivot["classification"] = df_pivot["classification"].fillna("Unclassified")
        group_cols = ["district", "block"] if has_district else ["block"]

        pivot = pd.pivot_table(
            df_pivot, index=group_cols, columns="classification",
            values=df_pivot.columns[0], aggfunc="count", fill_value=0
        )
        class_order = [c for c in class_order_full if c in pivot.columns]
        pivot = pivot[class_order]
        pivot["Total"] = pivot.sum(axis=1)
        pivot = pivot.sort_index()

        row_label_headers = ["District", "Block"] if has_district else ["Block"]
        pivot_headers = row_label_headers + class_order + ["Total"]
        ws.write_row(row, 0, pivot_headers, f["hdr"])
        row += 1

        label_col_count = len(row_label_headers)
        totals = [0] * (len(class_order) + 1)
        for idx_val, r in pivot.iterrows():
            if has_district:
                dist_val, block_val = idx_val
                ws.write(row, 0, dist_val, f["normal"])
                ws.write(row, 1, block_val, f["normal"])
            else:
                ws.write(row, 0, idx_val, f["normal"])

            row_total = 0
            for j, cls in enumerate(class_order):
                val = int(r[cls])
                ws.write_number(row, label_col_count + j, val, f["normal_center"])
                row_total += val
                totals[j] += val
            ws.write_number(row, label_col_count + len(class_order), row_total, f["total_center"])
            totals[-1] += row_total
            row += 1

        ws.write(row, 0, "Total", f["total"])
        if has_district:
            ws.write(row, 1, "", f["total"])
        for j, tot in enumerate(totals):
            ws.write_number(row, label_col_count + j, tot, f["total_center"])
        row += 3

        ws.set_column(0, 0, 18)
        if has_district:
            ws.set_column(1, 1, 18)
        for j in range(len(class_order) + 1):
            ws.set_column(label_col_count + j, label_col_count + j, 13)

    ws.freeze_panes(4, 0)


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def main():
    if len(sys.argv) < 2:
        print("Usage: python formatting.py <input_file.xlsx> [output_file.xlsx]")
        sys.exit(1)

    input_file = sys.argv[1]
    if len(sys.argv) >= 3:
        output_file = sys.argv[2]
    else:
        base, ext = os.path.splitext(input_file)
        output_file = f"{base}_formatted.xlsx"

    print(f"Reading: {input_file}")
    df = build_base_data(input_file)
    print(f"Final combined data: {df.shape[0]:,} rows, {df.shape[1]} columns")

    print(f"\n[INFO] Writing output (xlsxwriter fast mode): {output_file}")
    with pd.ExcelWriter(
        output_file,
        engine="xlsxwriter",
        engine_kwargs={"options": {"strings_to_urls": False}},
    ) as writer:
        formats = build_formats(writer.book)
        writer._egram_formats = formats  # stash for write_data_sheets()

        # Summary sheet created FIRST so it ends up as the leftmost/active tab
        build_summary_sheet(writer, df, formats)

        # Data sheets (auto-split if > ROWS_PER_SHEET rows)
        write_data_sheets(writer, df)

    print(f"Saved formatted report: {output_file}")


if __name__ == "__main__":
    main()
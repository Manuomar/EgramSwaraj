"""
formatting.py
----------------------
TARGET_TABLE = [
    "voucher_wise_summary_report",
    "voucher_wise_summary_report_payment",
    "image_classification_results",
] 

Converts a raw eGramSwaraj "All_Tables_Export_<District>_<timestamp>.xlsx" file
(exported from MySQL, containing voucher_wise_summary_report,
voucher_wise_summary_report_pay, and image_classification_results sheets)
into a single formatted report workbook:

  - Sheet1        : full voucher data + classification + vendor_name /
                     vendor_amount / vendor_mode columns, colored header,
                     autofilter, frozen header row
  - Summary       : classification-wise summary + district+block-wise pivot
                     table (placed as the first sheet)

USAGE:
    python formatting.py <input_file.xlsx> [output_file.xlsx]

If output_file is omitted, it is saved as "<input_file>_formatted.xlsx"
in the same folder.

Requires: pandas, openpyxl  (pip install pandas openpyxl --break-system-packages)
"""

import sys
import os
import pandas as pd
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.dataframe import dataframe_to_rows

FONT_NAME = "Arial"


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def find_sheet(xls, keyword):
    """Find a sheet name containing `keyword` (case-insensitive)."""
    for name in xls.sheet_names:
        if keyword.lower() in name.lower():
            return name
    return None


def build_base_data(input_file):
    """Join voucher_wise_summary_report + image_classification_results
    + voucher_wise_summary_report_pay into one dataframe."""

    xls = pd.ExcelFile(input_file)

    vwsr_sheet = find_sheet(xls, "voucher_wise_summary_report")
    pay_sheet = find_sheet(xls, "voucher_wise_summary_report_pay")
    icr_sheet = find_sheet(xls, "image_classification")

    if vwsr_sheet is None:
        raise ValueError("Could not find a 'voucher_wise_summary_report' sheet in this file.")

    vwsr = pd.read_excel(xls, sheet_name=vwsr_sheet)
    print(f"  - Loaded '{vwsr_sheet}': {len(vwsr)} rows")

    # ---- 1. Join classification data ----
    if icr_sheet:
        icr = pd.read_excel(xls, sheet_name=icr_sheet)
        print(f"  - Loaded '{icr_sheet}': {len(icr)} rows")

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

    # ---- 2. Join vendor pay details ----
    if pay_sheet:
        pay = pd.read_excel(xls, sheet_name=pay_sheet)
        print(f"  - Loaded '{pay_sheet}': {len(pay)} rows")

        # link pay rows -> vwsr.sno via vwsr_sno, then -> unique key
        key_col = "voucher_details_url" if "voucher_details_url" in vwsr.columns else "sno"
        sno_to_key = vwsr.set_index("sno")[key_col]
        pay = pay.copy()
        pay[key_col] = pay["vwsr_sno"].map(sno_to_key)

        pay_sorted = pay.sort_values("sno")

        def agg_group(g):
            names = g["name"].fillna("").astype(str)
            amounts = g["amount"].fillna(0)
            modes = g["mode"].fillna("").astype(str)
            return pd.Series({
                "vendor_name": " | ".join(names),
                "vendor_amount": " | ".join(
                    amounts.apply(lambda x: f"{x:,.2f}" if pd.notna(x) else "").tolist()
                ),
                "vendor_mode": " | ".join(modes),
            })

        grouped = pay_sorted.groupby(key_col, sort=False).apply(agg_group).reset_index()
        merged = merged.merge(grouped, on=key_col, how="left")

        # sanity check
        def parse_amt(s):
            if pd.isna(s) or s == "":
                return 0
            return sum(float(x.replace(",", "")) for x in s.split(" | "))

        if "amount_in_rs" in merged.columns:
            check_sum = merged["vendor_amount"].apply(parse_amt)
            mismatches = (check_sum.round(1) != merged["amount_in_rs"].round(1)).sum()
            print(f"  - Vendor-amount sanity check: {mismatches} mismatches out of {len(merged)} rows")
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
    # Keeps each district's rows together as one contiguous block instead
    # of interleaved, while preserving the original relative row order
    # within each district (stable sort).
    if "district" in merged.columns:
        merged = merged.sort_values(by="district", kind="stable")

    # ---- 6. Regenerate 'sno' as our own clean serial number ----
    # The DB's original sno can repeat/be wrong once data from multiple
    # districts is combined into one file, so we overwrite it with a
    # fresh sequential 1..N based on final row order.
    merged = merged.reset_index(drop=True)
    if "sno" in merged.columns:
        merged["sno"] = range(1, len(merged) + 1)

    return merged


# --------------------------------------------------------------------------
# Formatting
# --------------------------------------------------------------------------
def style_data_sheet(ws, df):
    header_font = Font(name=FONT_NAME, size=10, bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)

    max_col = ws.max_column
    max_row = ws.max_row
    for col in range(1, max_col + 1):
        cell = ws.cell(row=1, column=col)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_align

    ws.row_dimensions[1].height = 22
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(max_col)}{max_row}"

    default_width = 14
    wide_cols = {
        "particulars": 30, "vendor_name": 28, "vendor_amount": 20,
        "activity_name": 22, "scheme_name": 20, "account_head": 18,
        "voucher_details_url": 20, "file_url": 20, "village": 16,
    }
    for i, col_name in enumerate(df.columns, start=1):
        ws.column_dimensions[get_column_letter(i)].width = wide_cols.get(col_name, default_width)

    ws.sheet_view.topLeftCell = "A1"
    ws.sheet_view.pane.topLeftCell = "A2"


def build_summary_sheet(wb, df):
    title_font = Font(name=FONT_NAME, size=16, bold=True, color="FFFFFF")
    title_fill = PatternFill("solid", fgColor="1F4E78")
    subtitle_font = Font(name=FONT_NAME, size=10, italic=True, color="595959")
    section_font = Font(name=FONT_NAME, size=12, bold=True, color="FFFFFF")
    section_fill = PatternFill("solid", fgColor="2E75B6")
    total_font = Font(name=FONT_NAME, size=10, bold=True)
    total_fill = PatternFill("solid", fgColor="D9E1F2")
    normal_font = Font(name=FONT_NAME, size=10)
    hdr_font = Font(name=FONT_NAME, size=10, bold=True, color="FFFFFF")
    hdr_fill = PatternFill("solid", fgColor="4472C4")
    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    center = Alignment(horizontal="center", vertical="center")
    left = Alignment(horizontal="left", vertical="center")

    ws = wb.create_sheet("Summary", 0)

    ws.merge_cells("A1:H1")
    ws["A1"] = "eGramSwaraj Payment Voucher — Classification Summary Report"
    ws["A1"].font = title_font
    ws["A1"].fill = title_fill
    ws["A1"].alignment = center
    ws.row_dimensions[1].height = 28

    ws.merge_cells("A2:H2")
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
    ws["A2"] = (
        f"District(s): {district_label}  |  Blocks: {total_blocks}  |  Villages: {total_villages}  |  "
        f"Total Vouchers: {len(df):,}  |  Generated: {pd.Timestamp.now().strftime('%d-%b-%Y')}"
    )
    ws["A2"].font = subtitle_font
    ws["A2"].alignment = center
    ws.row_dimensions[2].height = 18

    row = 4

    # ---- Section 1: classification summary ----
    ws.merge_cells(f"A{row}:D{row}")
    ws[f"A{row}"] = "1. Classification-wise Summary"
    ws[f"A{row}"].font = section_font
    ws[f"A{row}"].fill = section_fill
    ws[f"A{row}"].alignment = left
    ws.row_dimensions[row].height = 20
    row += 1

    headers = ["Classification", "Count", "% of Total", "Avg. Confidence (%)"]
    for i, h in enumerate(headers):
        c = ws.cell(row=row, column=1 + i, value=h)
        c.font = hdr_font
        c.fill = hdr_fill
        c.alignment = center
        c.border = border
    header_row1 = row
    row += 1

    class_summary = (
        df.groupby("classification", dropna=False)
        .agg(Count=("classification", "size"), AvgConf=("confidence", "mean"))
        .reset_index()
        .sort_values("Count", ascending=False)
    )
    class_summary["classification"] = class_summary["classification"].fillna("Unclassified")

    data_start1 = row
    for _, r in class_summary.iterrows():
        ws.cell(row=row, column=1, value=r["classification"]).font = normal_font
        ws.cell(row=row, column=2, value=int(r["Count"])).font = normal_font
        ws.cell(row=row, column=3,
                value=f"=B{row}/B{header_row1 + len(class_summary) + 1}").font = normal_font
        avg_conf = round(r["AvgConf"], 2) if pd.notna(r["AvgConf"]) else 0
        ws.cell(row=row, column=4, value=avg_conf).font = normal_font
        for col in range(1, 5):
            ws.cell(row=row, column=col).border = border
            if col != 1:
                ws.cell(row=row, column=col).alignment = center
        ws.cell(row=row, column=3).number_format = "0.0%"
        row += 1

    ws.cell(row=row, column=1, value="Total").font = total_font
    ws.cell(row=row, column=2, value=f"=SUM(B{data_start1}:B{row-1})").font = total_font
    ws.cell(row=row, column=3, value=1).font = total_font
    ws.cell(row=row, column=3).number_format = "0.0%"
    ws.cell(row=row, column=4, value=f"=AVERAGE(D{data_start1}:D{row-1})").font = total_font
    for col in range(1, 5):
        ws.cell(row=row, column=col).fill = total_fill
        ws.cell(row=row, column=col).border = border
        if col != 1:
            ws.cell(row=row, column=col).alignment = center
    row += 3

    # ---- Section 2: District-wise Summary (only shown when multiple districts) ----
    has_district = "district" in df.columns
    districts_present = sorted(df["district"].dropna().unique().tolist()) if has_district else []
    multi_district = len(districts_present) > 1

    if multi_district:
        ws.merge_cells(f"A{row}:D{row}")
        ws[f"A{row}"] = "2. District-wise Summary"
        ws[f"A{row}"].font = section_font
        ws[f"A{row}"].fill = section_fill
        ws[f"A{row}"].alignment = left
        ws.row_dimensions[row].height = 20
        row += 1

        df_dist = df.copy()
        df_dist["classification"] = df_dist["classification"].fillna("Unclassified")
        class_order_full = list(class_summary["classification"])

        dist_pivot = pd.pivot_table(
            df_dist, index="district", columns="classification",
            values=df_dist.columns[0], aggfunc="count", fill_value=0
        )
        class_order_d = [c for c in class_order_full if c in dist_pivot.columns]
        dist_pivot = dist_pivot[class_order_d]
        dist_pivot["Total"] = dist_pivot.sum(axis=1)
        dist_pivot = dist_pivot.sort_index()

        dist_headers = ["District"] + class_order_d + ["Total"]
        for i, h in enumerate(dist_headers):
            c = ws.cell(row=row, column=1 + i, value=h)
            c.font = hdr_font
            c.fill = hdr_fill
            c.alignment = center
            c.border = border
        row += 1

        dist_data_start = row
        for dist_name, r in dist_pivot.iterrows():
            ws.cell(row=row, column=1, value=dist_name).font = normal_font
            ws.cell(row=row, column=1).border = border
            for j, cls in enumerate(class_order_d):
                cell = ws.cell(row=row, column=2 + j, value=int(r[cls]))
                cell.font = normal_font
                cell.alignment = center
                cell.border = border
            total_col = 2 + len(class_order_d)
            cell = ws.cell(
                row=row, column=total_col,
                value=f"=SUM(B{row}:{get_column_letter(total_col - 1)}{row})"
            )
            cell.font = total_font
            cell.alignment = center
            cell.border = border
            row += 1

        ws.cell(row=row, column=1, value="Total").font = total_font
        ws.cell(row=row, column=1).fill = total_fill
        ws.cell(row=row, column=1).border = border
        for j in range(len(class_order_d) + 1):
            col = 2 + j
            letter = get_column_letter(col)
            cell = ws.cell(
                row=row, column=col,
                value=f"=SUM({letter}{dist_data_start}:{letter}{row-1})"
            )
            cell.font = total_font
            cell.fill = total_fill
            cell.alignment = center
            cell.border = border
        row += 3

    # ---- Section 3: District + Block-wise pivot (kept exactly as before) ----
    has_block = "block" in df.columns

    if has_block:
        section_num = "3" if multi_district else "2"
        ws.merge_cells(f"A{row}:D{row}")
        title2 = f"{section_num}. District & Block-wise Classification Breakdown" if has_district else f"{section_num}. Block-wise Classification Breakdown"
        ws[f"A{row}"] = title2
        ws[f"A{row}"].font = section_font
        ws[f"A{row}"].fill = section_fill
        ws[f"A{row}"].alignment = left
        ws.row_dimensions[row].height = 20
        row += 1

        df_pivot = df.copy()
        df_pivot["classification"] = df_pivot["classification"].fillna("Unclassified")

        # Group by (district, block) if district exists, else just block
        group_cols = ["district", "block"] if has_district else ["block"]

        pivot = pd.pivot_table(
            df_pivot, index=group_cols, columns="classification",
            values=df_pivot.columns[0], aggfunc="count", fill_value=0
        )
        class_order = list(class_summary["classification"])
        class_order = [c for c in class_order if c in pivot.columns]
        pivot = pivot[class_order]
        pivot["Total"] = pivot.sum(axis=1)
        pivot = pivot.sort_index()

        row_label_headers = ["District", "Block"] if has_district else ["Block"]
        pivot_headers = row_label_headers + class_order + ["Total"]
        for i, h in enumerate(pivot_headers):
            c = ws.cell(row=row, column=1 + i, value=h)
            c.font = hdr_font
            c.fill = hdr_fill
            c.alignment = center
            c.border = border
        row += 1

        label_col_count = len(row_label_headers)
        pivot_data_start = row
        for idx_val, r in pivot.iterrows():
            if has_district:
                dist_val, block_val = idx_val
                ws.cell(row=row, column=1, value=dist_val).font = normal_font
                ws.cell(row=row, column=1).border = border
                ws.cell(row=row, column=2, value=block_val).font = normal_font
                ws.cell(row=row, column=2).border = border
            else:
                ws.cell(row=row, column=1, value=idx_val).font = normal_font
                ws.cell(row=row, column=1).border = border

            for j, cls in enumerate(class_order):
                cell = ws.cell(row=row, column=label_col_count + 1 + j, value=int(r[cls]))
                cell.font = normal_font
                cell.alignment = center
                cell.border = border
            total_col = label_col_count + 1 + len(class_order)
            first_data_col = get_column_letter(label_col_count + 1)
            last_data_col = get_column_letter(total_col - 1)
            cell = ws.cell(
                row=row, column=total_col,
                value=f"=SUM({first_data_col}{row}:{last_data_col}{row})"
            )
            cell.font = total_font
            cell.alignment = center
            cell.border = border
            row += 1

        ws.cell(row=row, column=1, value="Total")
        ws.cell(row=row, column=1).font = total_font
        ws.cell(row=row, column=1).fill = total_fill
        ws.cell(row=row, column=1).border = border
        if has_district:
            ws.cell(row=row, column=2).fill = total_fill
            ws.cell(row=row, column=2).border = border
        for j in range(len(class_order) + 1):
            col = label_col_count + 1 + j
            letter = get_column_letter(col)
            cell = ws.cell(
                row=row, column=col,
                value=f"=SUM({letter}{pivot_data_start}:{letter}{row-1})"
            )
            cell.font = total_font
            cell.fill = total_fill
            cell.alignment = center
            cell.border = border
        row += 3

        ws.column_dimensions["A"].width = 18
        if has_district:
            ws.column_dimensions["B"].width = 18
        for j in range(len(class_order) + 1):
            ws.column_dimensions[get_column_letter(label_col_count + 1 + j)].width = 13

    ws.freeze_panes = "A5"
    ws.sheet_view.topLeftCell = "A1"
    ws.sheet_view.pane.topLeftCell = "A5"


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
    print(f"Final combined data: {df.shape[0]} rows, {df.shape[1]} columns")

    wb = openpyxl.Workbook()
    ws_data = wb.active
    ws_data.title = "Sheet1"
    for r in dataframe_to_rows(df, index=False, header=True):
        ws_data.append(r)
    style_data_sheet(ws_data, df)

    build_summary_sheet(wb, df)
    wb.active = 0  # open on Summary sheet

    wb.save(output_file)
    print(f"Saved formatted report: {output_file}")


if __name__ == "__main__":
    main()
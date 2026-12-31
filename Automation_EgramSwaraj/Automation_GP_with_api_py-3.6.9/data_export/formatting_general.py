"""
formatting_general.py
----------------------
A GENERAL, CONFIG-DRIVEN version of formatting.py.

Instead of hardcoded column names, you describe your tables and joins in
the CONFIG dict below. The script will then:

  1. Auto-detect which sheet(s) in the input workbook belong to which
     table, purely by looking at each sheet's COLUMNS (not its name).
     This means it doesn't matter if a table got split across multiple
     sheets (e.g. because it exceeded Excel's ~1,000,000 row limit) or if
     sheet names got truncated/renamed by the export tool — as long as a
     sheet contains all of a table's "signature_columns", it is recognized
     and combined with any other parts of the same table automatically.

  2. Join every other table into your chosen "primary_table":
       - "one_to_one"  joins  -> simple column-for-column merge
                                  (e.g. attaching a classification label
                                  to each voucher row)
       - "one_to_many" joins  -> groups the secondary table by a link
                                  column and concatenates the requested
                                  columns with a separator (default "|")
                                  into a single cell per primary-table row
                                  (e.g. multiple vendor payments per
                                  voucher combined into one cell)

  3. Build the same styled "Sheet1" (raw+joined data, colored header,
     autofilter, frozen header) and "Summary" (classification-wise +
     district/block-wise pivot) sheets as before.

HOW TO USE:
    1. Edit the CONFIG dict below for your table's columns.
    2. Run:  python formatting_general.py <input_file.xlsx> [output_file.xlsx]

Requires: pandas, openpyxl  (pip install pandas openpyxl --break-system-packages)
"""

import sys
import os
import re
import pandas as pd
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.dataframe import dataframe_to_rows

FONT_NAME = "Arial"


# ==========================================================================
# CONFIG — edit this section for your own data. Defaults below match the
# eGramSwaraj voucher / classification / payment export used so far.
# ==========================================================================
CONFIG = {
    # The table every other table gets joined INTO.
    "primary_table": "vwsr",

    # ---- 1. Table auto-detection ----
    # For each table, list the columns that MUST ALL be present in a sheet
    # for it to count as (a part of) that table. Pick columns that are
    # unique to that table so sheets don't get misclassified — e.g. don't
    # use "sno" alone if more than one table has a "sno" column.
    "tables": {
        "vwsr": {
            "signature_columns": ["sno", "voucher_details_url", "amount_in_rs"],
        },
        "icr": {
            "signature_columns": ["voucher_sno", "classification", "confidence"],
        },
        "pay": {
            "signature_columns": ["vwsr_sno", "amount", "mode"],
        },
    },

    # ---- 2. Joins ----
    "joins": [
        {
            "table": "icr",
            "type": "one_to_one",
            "left_on": "sno",              # column in primary_table
            "right_on": "voucher_sno",     # column in the joined table
            "pull_columns": ["classification", "confidence"],
        },
        {
            "table": "pay",
            "type": "one_to_many",
            "link_column": "vwsr_sno",     # column in `pay` pointing back to vwsr
            "primary_key": "sno",          # column in vwsr that link_column refers to
            # `unique_anchor`: a column that is guaranteed unique across the
            # WHOLE primary table, even after combining multiple sheets /
            # districts. Needed because `primary_key` (e.g. raw "sno") can
            # repeat once several districts/sheets are combined into one
            # file (each district's own export often restarts sno at 1).
            # If your primary_key is already globally unique, just set
            # this to the same value as primary_key.
            "unique_anchor": "voucher_details_url",
            "separator": "|",
            # secondary_column -> output_column_name
            "pull_columns": {
                "name": "vendor_name",
                "amount": "vendor_amount",
                "mode": "vendor_mode",
            },
        },
    ],

    # ---- 3. Output shaping ----
    "drop_columns": [
        "activity_details_fetched", "expenditure_details_fetched", "image_classified",
    ],
    "insert_after_column": "amount_in_rs",   # newly-joined columns placed right after this
    "group_by_column": "district",            # optional; groups rows like a filter would
    "regenerate_column": "sno",                # optional; overwritten with a clean 1..N serial

    # ---- 4. Summary sheet ----
    # Which column holds the classification label, and which holds the
    # confidence score, for the Summary sheet's classification breakdown.
    "classification_column": "classification",
    "confidence_column": "confidence",
    "district_column": "district",
    "block_column": "block",
    "village_column": "village",
}


# --------------------------------------------------------------------------
# Generic multi-sheet table loading (config-driven)
# --------------------------------------------------------------------------
def _natural_part_key(name):
    """Sort key so 'sheet_1' loads before 'sheet_2', 'sheet_10' etc."""
    m = re.search(r"_(\d+)$", name)
    return int(m.group(1)) if m else 0


def _sheet_columns(xls, name):
    """Cheaply peek at a sheet's header row only (no full read)."""
    try:
        return set(c.lower() for c in pd.read_excel(xls, sheet_name=name, nrows=0).columns)
    except Exception:
        return set()


def _classify_sheet(cols, table_defs):
    """Return the table_key whose signature_columns are ALL present in
    `cols`. If more than one table matches, the one with the MOST
    matching signature columns wins (most specific match)."""
    best_key, best_score = None, 0
    for key, spec in table_defs.items():
        sig = set(c.lower() for c in spec["signature_columns"])
        if sig.issubset(cols):
            if len(sig) > best_score:
                best_key, best_score = key, len(sig)
    return best_key


def load_all_tables(xls, table_defs):
    """Scan every sheet once, classify it, group parts by table, sort into
    natural order, and concatenate. Returns {table_key: dataframe}."""
    sheet_table = {}
    for name in xls.sheet_names:
        cols = _sheet_columns(xls, name)
        key = _classify_sheet(cols, table_defs)
        if key:
            sheet_table.setdefault(key, []).append(name)

    combined = {}
    for key, sheet_names in sheet_table.items():
        sheet_names = sorted(sheet_names, key=_natural_part_key)
        frames = []
        for name in sheet_names:
            part = pd.read_excel(xls, sheet_name=name)
            frames.append(part)
            print(f"  - Loaded '{name}' (table '{key}'): {len(part)} rows")
        df = pd.concat(frames, ignore_index=True) if len(frames) > 1 else frames[0]
        if len(frames) > 1:
            print(f"  - Combined {len(frames)} sheets into table '{key}': {len(df)} rows total")
        combined[key] = df

    missing = [k for k in table_defs if k not in combined]
    if missing:
        print(f"  ! WARNING: no sheets matched for table(s): {missing}. "
              f"Check their 'signature_columns' in CONFIG.")

    return combined


# --------------------------------------------------------------------------
# Generic join engine (config-driven)
# --------------------------------------------------------------------------
def apply_joins(tables, config):
    primary_key_name = config["primary_table"]
    primary = tables[primary_key_name].copy()

    for join in config["joins"]:
        table_key = join["table"]
        if table_key not in tables:
            print(f"  ! Skipping join for '{table_key}' — table not found in workbook.")
            continue
        secondary = tables[table_key]

        if join["type"] == "one_to_one":
            left_on, right_on = join["left_on"], join["right_on"]
            pull_cols = join["pull_columns"]
            cols_to_take = [right_on] + [c for c in pull_cols if c != right_on]
            primary = primary.merge(
                secondary[cols_to_take],
                left_on=left_on, right_on=right_on, how="left",
                suffixes=("", f"_{table_key}"),
            )
            if right_on != left_on and right_on in primary.columns:
                primary = primary.drop(columns=[right_on])

        elif join["type"] == "one_to_many":
            link_col = join["link_column"]
            primary_key = join["primary_key"]
            anchor = join.get("unique_anchor", primary_key)
            sep = join.get("separator", "|")
            pull_map = join["pull_columns"]  # {secondary_col: output_col}

            # map primary_key -> anchor using the primary table itself
            key_to_anchor = primary.set_index(primary_key)[anchor]
            sec = secondary.copy()
            sec[anchor] = sec[link_col].map(key_to_anchor)

            secondary_cols = list(pull_map.keys())

            def agg_group(g, cols=secondary_cols):
                out = {}
                for c in cols:
                    vals = g[c].fillna("").astype(str)
                    out[pull_map[c]] = sep.join(vals.tolist())
                return pd.Series(out)

            grouped = sec.groupby(anchor, sort=False).apply(agg_group).reset_index()
            primary = primary.merge(grouped, on=anchor, how="left")

        else:
            print(f"  ! Unknown join type '{join['type']}' for table '{table_key}' — skipped.")

    return primary


def reshape_output(df, config):
    # ---- Reorder: newly-joined columns placed right after a chosen column ----
    joined_output_cols = []
    for join in config["joins"]:
        if join["type"] == "one_to_one":
            joined_output_cols += join["pull_columns"]
        elif join["type"] == "one_to_many":
            joined_output_cols += list(join["pull_columns"].values())

    cols = list(df.columns)
    for c in joined_output_cols:
        if c in cols:
            cols.remove(c)
    anchor_col = config.get("insert_after_column")
    if anchor_col and anchor_col in cols:
        idx = cols.index(anchor_col) + 1
    else:
        idx = len(cols)
    new_order = cols[:idx] + [c for c in joined_output_cols if c in df.columns] + cols[idx:]
    df = df[[c for c in new_order if c in df.columns]]

    # ---- Drop unwanted columns ----
    drop_cols = config.get("drop_columns", [])
    df = df.drop(columns=[c for c in drop_cols if c in df.columns])

    # ---- Group rows (like using a filter), stable order preserved ----
    group_col = config.get("group_by_column")
    if group_col and group_col in df.columns:
        df = df.sort_values(by=group_col, kind="stable")

    # ---- Regenerate a clean serial number ----
    df = df.reset_index(drop=True)
    regen_col = config.get("regenerate_column")
    if regen_col and regen_col in df.columns:
        df[regen_col] = range(1, len(df) + 1)

    return df


def build_base_data(input_file, config):
    xls = pd.ExcelFile(input_file)
    tables = load_all_tables(xls, config["tables"])

    if config["primary_table"] not in tables:
        raise ValueError(
            f"Could not find any sheet matching the primary table "
            f"'{config['primary_table']}'. Check its 'signature_columns' in CONFIG."
        )

    merged = apply_joins(tables, config)
    merged = reshape_output(merged, config)
    return merged


# --------------------------------------------------------------------------
# Formatting (unchanged from formatting.py, just reads column names from CONFIG)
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


def build_summary_sheet(wb, df, config):
    cls_col = config["classification_column"]
    conf_col = config["confidence_column"]
    dist_col = config.get("district_column", "district")
    block_col = config.get("block_column", "block")
    village_col = config.get("village_column", "village")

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
    ws["A1"] = "Classification Summary Report"
    ws["A1"].font = title_font
    ws["A1"].fill = title_fill
    ws["A1"].alignment = center
    ws.row_dimensions[1].height = 28

    ws.merge_cells("A2:H2")
    districts = sorted(df[dist_col].dropna().unique().tolist()) if dist_col in df.columns else []
    if len(districts) == 0:
        district_label = "N/A"
    elif len(districts) == 1:
        district_label = districts[0]
    elif len(districts) <= 4:
        district_label = ", ".join(districts)
    else:
        district_label = f"{len(districts)} Districts"
    total_blocks = df[block_col].nunique() if block_col in df.columns else 0
    total_villages = df[village_col].nunique() if village_col in df.columns else 0
    ws["A2"] = (
        f"District(s): {district_label}  |  Blocks: {total_blocks}  |  Villages: {total_villages}  |  "
        f"Total Rows: {len(df):,}  |  Generated: {pd.Timestamp.now().strftime('%d-%b-%Y')}"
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
        df.groupby(cls_col, dropna=False)
        .agg(Count=(cls_col, "size"), AvgConf=(conf_col, "mean"))
        .reset_index()
        .sort_values("Count", ascending=False)
    )
    class_summary[cls_col] = class_summary[cls_col].fillna("Unclassified")

    data_start1 = row
    for _, r in class_summary.iterrows():
        ws.cell(row=row, column=1, value=r[cls_col]).font = normal_font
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
    has_district = dist_col in df.columns
    districts_present = sorted(df[dist_col].dropna().unique().tolist()) if has_district else []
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
        df_dist[cls_col] = df_dist[cls_col].fillna("Unclassified")
        class_order_full = list(class_summary[cls_col])

        dist_pivot = pd.pivot_table(
            df_dist, index=dist_col, columns=cls_col,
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

    # ---- Section 3: District + Block-wise pivot ----
    has_block = block_col in df.columns

    if has_block:
        section_num = "3" if multi_district else "2"
        ws.merge_cells(f"A{row}:D{row}")
        title2 = (f"{section_num}. District & Block-wise Classification Breakdown"
                  if has_district else f"{section_num}. Block-wise Classification Breakdown")
        ws[f"A{row}"] = title2
        ws[f"A{row}"].font = section_font
        ws[f"A{row}"].fill = section_fill
        ws[f"A{row}"].alignment = left
        ws.row_dimensions[row].height = 20
        row += 1

        df_pivot = df.copy()
        df_pivot[cls_col] = df_pivot[cls_col].fillna("Unclassified")

        group_cols = [dist_col, block_col] if has_district else [block_col]

        pivot = pd.pivot_table(
            df_pivot, index=group_cols, columns=cls_col,
            values=df_pivot.columns[0], aggfunc="count", fill_value=0
        )
        class_order = list(class_summary[cls_col])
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
        print("Usage: python formatting_general.py <input_file.xlsx> [output_file.xlsx]")
        sys.exit(1)

    input_file = sys.argv[1]
    if len(sys.argv) >= 3:
        output_file = sys.argv[2]
    else:
        base, ext = os.path.splitext(input_file)
        output_file = f"{base}_formatted.xlsx"

    print(f"Reading: {input_file}")
    df = build_base_data(input_file, CONFIG)
    print(f"Final combined data: {df.shape[0]} rows, {df.shape[1]} columns")

    wb = openpyxl.Workbook()
    ws_data = wb.active
    ws_data.title = "Sheet1"
    for r in dataframe_to_rows(df, index=False, header=True):
        ws_data.append(r)
    style_data_sheet(ws_data, df)

    build_summary_sheet(wb, df, CONFIG)
    wb.active = 0  # open on Summary sheet

    wb.save(output_file)
    print(f"Saved formatted report: {output_file}")


if __name__ == "__main__":
    main()

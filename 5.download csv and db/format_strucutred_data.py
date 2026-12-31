"""
build_master_report.py
-----------------------
eGramSwaraj Gonda export ki 2 sheets ko merge karke ek MASTER sheet banata hai:
  - Structured_data_results : voucher/bill level data
  - Structured_data_items   : har voucher ke items (1-to-many)

Items ko group karke voucher-level pipe (|) separated string bana diya jata hai
(item_name, quantity, rate, amount alag-alag columns me). "is_success" aur
"error_msg" (blur/error wale) columns drop kar diye jaate hain kyunki inme
koi useful signal nahi hota (sab rows already successful hote hain).

Usage:
    python3 build_master_report.py <input.xlsx> <output.xlsx>
"""

import sys
import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter


RESULTS_SHEET = "Structured_data_results"
ITEMS_SHEET = "Structured_data_items"

# Ye columns master me nahi chahiye
DROP_COLS = ["is_success", "error_msg", "status_code","extracted_json","created_at"]

# Amount-type columns jinpe number format lagana hai (agar value numeric ho)
NUMERIC_COLS = {"subtotal", "cgst", "sgst", "igst", "gst_amount", "grand_total", "tds"}

# Har column ki max width (bahut lambi text wale columns ko wrap na hone do)
MAX_COL_WIDTH = 45


def load_sheets(input_path: str):
    """Dono sheets ko dataframe me load karo."""
    print(f"[INFO] Load ho raha hai: {input_path}")
    results_df = pd.read_excel(input_path, sheet_name=RESULTS_SHEET, engine="openpyxl")
    items_df = pd.read_excel(input_path, sheet_name=ITEMS_SHEET, engine="openpyxl")
    print(f"[INFO] Results rows: {len(results_df)} | Items rows: {len(items_df)}")
    return results_df, items_df


def build_pipe_col(series: pd.Series) -> str:
    """Multiple values ho to '|' se joint karo, warna single value hi return karo."""
    vals = [str(v) for v in series if pd.notna(v) and str(v).strip() != ""]
    return "|".join(vals)


def aggregate_items(items_df: pd.DataFrame) -> pd.DataFrame:
    """
    Har voucher (structured_data_sno) ke saare items ko ek row me collapse karo.
    Agar 1 se zyada item hai to '|' separator use hoga.
    """
    print("[INFO] Items ko voucher-wise aggregate kiya ja raha hai (| separator)...")
    agg = (
        items_df.groupby("structured_data_sno")
        .agg(
            items=("item_name", build_pipe_col),
            quantity=("quantity", build_pipe_col),
            rate=("rate", build_pipe_col),
            amount=("amount", build_pipe_col),
        )
        .reset_index()
        .rename(columns={"structured_data_sno": "sno"})
    )
    return agg


def build_master(results_df: pd.DataFrame, items_agg: pd.DataFrame) -> pd.DataFrame:
    """Results + aggregated items ko merge karke final master banao."""
    print("[INFO] Master sheet ban rahi hai...")

    # Purana 'items' JSON column hata do - naye pipe-separated columns aayenge
    if "items" in results_df.columns:
        results_df = results_df.drop(columns=["items"])

    # Unwanted columns drop karo (jo present hain unhi ko)
    cols_to_drop = [c for c in DROP_COLS if c in results_df.columns]
    if cols_to_drop:
        print(f"[INFO] Ye columns drop ho rahe hain: {cols_to_drop}")
        results_df = results_df.drop(columns=cols_to_drop)

    master = results_df.merge(items_agg, on="sno", how="left")

    # Jin vouchers me item nahi mila unke liye empty string rakho, NaN nahi
    for col in ["items", "quantity", "rate", "amount"]:
        master[col] = master[col].fillna("")

    return master


def format_master(output_path: str):
    """
    Master sheet pe proper formatting lagao:
    - Bold header row with color fill + freeze pane + autofilter
    - Column widths content ke hisaab se (capped)
    - Numeric columns me right-align + comma/decimal number format
    - Thin borders har cell pe, professional font (Calibri)
    """
    print("[INFO] Formatting apply ho rahi hai...")
    wb = load_workbook(output_path)
    ws = wb["Master"]

    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="305496", end_color="305496", fill_type="solid")
    header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    body_font = Font(name="Calibri", size=10)
    thin = Side(style="thin", color="D9D9D9")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    max_col = ws.max_column
    max_row = ws.max_row

    # --- Header row ---
    for col_idx in range(1, max_col + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_align
        cell.border = border
    ws.row_dimensions[1].height = 28

    # --- Body rows: font, border, alignment, number format ---
    header_names = [ws.cell(row=1, column=c).value for c in range(1, max_col + 1)]
    for col_idx, col_name in enumerate(header_names, start=1):
        is_numeric_col = col_name in NUMERIC_COLS
        for row_idx in range(2, max_row + 1):
            cell = ws.cell(row=row_idx, column=col_idx)
            cell.font = body_font
            cell.border = border
            if is_numeric_col:
                # Sirf tab number format do jab value actually numeric ho
                try:
                    cell.value = float(cell.value) if cell.value not in (None, "") else None
                    cell.number_format = "#,##0.00"
                    cell.alignment = Alignment(horizontal="right")
                except (TypeError, ValueError):
                    cell.alignment = Alignment(horizontal="left")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")

    # --- Column widths (content-based, capped) ---
    for col_idx, col_name in enumerate(header_names, start=1):
        col_letter = get_column_letter(col_idx)
        max_len = len(str(col_name))
        # Sirf pehle 200 rows check karo (speed ke liye), pura column sample kaafi hai
        for row_idx in range(2, min(max_row, 200) + 1):
            val = ws.cell(row=row_idx, column=col_idx).value
            if val is not None:
                max_len = max(max_len, len(str(val)))
        ws.column_dimensions[col_letter].width = min(max_len + 3, MAX_COL_WIDTH)

    # --- Freeze header row + autofilter + zoom ---
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    ws.sheet_view.zoomScale = 100

    wb.save(output_path)
    print("[INFO] Formatting complete.")


def main():
    if len(sys.argv) != 3:
        print("Usage: python3 build_master_report.py <input.xlsx> <output.xlsx>")
        sys.exit(1)

    input_path, output_path = sys.argv[1], sys.argv[2]

    results_df, items_df = load_sheets(input_path)
    items_agg = aggregate_items(items_df)
    master_df = build_master(results_df, items_agg)

    print(f"[INFO] Final master rows: {len(master_df)}, columns: {len(master_df.columns)}")
    print(f"[INFO] Master ko save kiya ja raha hai: {output_path}")
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        master_df.to_excel(writer, sheet_name="Master", index=False)

    format_master(output_path)

    print("[DONE] Master report ban gayi ✅")


if __name__ == "__main__":
    main()
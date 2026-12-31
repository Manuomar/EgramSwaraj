import os
import sys
import csv
import math
import sqlite3
from datetime import datetime, date
import mysql.connector

# Excel support
try:
    import pandas as pd
    PANDAS_AVAILABLE = True
except ImportError:
    PANDAS_AVAILABLE = False

# Import local config
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, CURRENT_DIR)

try:
    import config
except ImportError:
    # Fallback if config.py is missing
    class config:
        DB_CONFIG = {"host": "localhost", "user": "root", "password": "", "database": "egram_all_data_2026_27", "port": 3306}
        EXPORT_FORMAT = "excel"
        TARGET_TABLE = "ALL"
        DISTRICT_FILTER = None
        MONTH_FILTER = None
        START_DATE = None
        END_DATE = None
        EXCEL_MAX_ROWS_PER_SHEET = 1_000_000
        FETCH_CHUNK_SIZE = 100_000
        OUTPUT_DIR = "data"

DB_CONFIG = getattr(config, "DB_CONFIG", {"host": "localhost", "user": "root", "password": "", "database": "egram_all_data_2026_27", "port": 3306})
EXPORT_FORMAT = getattr(config, "EXPORT_FORMAT", "excel")
TARGET_TABLE = getattr(config, "TARGET_TABLE", "ALL")
DISTRICT_FILTER = getattr(config, "DISTRICT_FILTER", None)
MONTH_FILTER = getattr(config, "MONTH_FILTER", None)
START_DATE = getattr(config, "START_DATE", None)
END_DATE = getattr(config, "END_DATE", None)
EXCEL_MAX_ROWS_PER_SHEET = getattr(config, "EXCEL_MAX_ROWS_PER_SHEET", 1_000_000)
FETCH_CHUNK_SIZE = getattr(config, "FETCH_CHUNK_SIZE", 100_000)
OUTPUT_DIR = getattr(config, "OUTPUT_DIR", "data")



def _connect():
    conn = mysql.connector.connect(**DB_CONFIG)
    # Large tables fetch karte waqt MySQL connection na tute isliye timeouts badhao
    cursor = conn.cursor()
    cursor.execute("SET SESSION net_read_timeout  = 3600")  # 1 hour
    cursor.execute("SET SESSION net_write_timeout = 3600")  # 1 hour
    cursor.execute("SET SESSION wait_timeout      = 28800") # 8 hours
    cursor.close()
    return conn


def has_column(cursor, table_name, column_name):
    """Check karta hai ki table me specific column hai ya nahi"""
    cursor.execute(f"SHOW COLUMNS FROM {table_name} LIKE '{column_name}'")
    return cursor.fetchone() is not None


def _as_list(val):
    if val is None:
        return []
    return [val] if isinstance(val, str) else list(val)


def build_where_clause(cursor, table_name):
    """Builds a combined WHERE clause for district + month + date filters.
    Handles tables that have district/month/date columns directly, and tables
    that only have a foreign key (voucher_sno / vwsr_sno) back to
    voucher_wise_summary_report, via a subquery."""

    conditions = []
    params = []

    fk_col = None
    if has_column(cursor, table_name, 'voucher_sno'):
        fk_col = 'voucher_sno'
    elif has_column(cursor, table_name, 'vwsr_sno'):
        fk_col = 'vwsr_sno'

    subquery_conditions = []
    subquery_params = []

    # ---- District filter ----
    districts = _as_list(DISTRICT_FILTER)
    if districts:
        if has_column(cursor, table_name, 'district'):
            placeholders = ', '.join(['%s'] * len(districts))
            conditions.append(f"district IN ({placeholders})")
            params += districts
            print(f"  -> Filtering '{table_name}' by Districts: {districts}")
        elif fk_col:
            placeholders = ', '.join(['%s'] * len(districts))
            subquery_conditions.append(f"district IN ({placeholders})")
            subquery_params += districts
            print(f"  -> Filtering '{table_name}' via {fk_col} for Districts: {districts}")
        else:
            print(f"  -> Note: '{table_name}' me district filter apply nahi ho payega (no 'district'/'{fk_col}' column).")

    # ---- Month filter ----
    months = _as_list(MONTH_FILTER)
    if months:
        if has_column(cursor, table_name, 'month'):
            placeholders = ', '.join(['%s'] * len(months))
            conditions.append(f"month IN ({placeholders})")
            params += months
            print(f"  -> Filtering '{table_name}' by Months: {months}")
        elif fk_col:
            placeholders = ', '.join(['%s'] * len(months))
            subquery_conditions.append(f"month IN ({placeholders})")
            subquery_params += months
            print(f"  -> Filtering '{table_name}' via {fk_col} for Months: {months}")
        else:
            print(f"  -> Note: '{table_name}' me month filter apply nahi ho payega (no 'month'/'{fk_col}' column).")

    # ---- Date filter ----
    if START_DATE:
        if has_column(cursor, table_name, 'voucher_date'):
            conditions.append("voucher_date >= %s")
            params.append(START_DATE)
            print(f"  -> Filtering '{table_name}' by Start Date >= {START_DATE}")
        elif fk_col:
            subquery_conditions.append("voucher_date >= %s")
            subquery_params.append(START_DATE)
            print(f"  -> Filtering '{table_name}' via {fk_col} for Start Date >= {START_DATE}")
        else:
            print(f"  -> Note: '{table_name}' me start date filter apply nahi ho payega (no 'voucher_date'/'{fk_col}' column).")

    if END_DATE:
        if has_column(cursor, table_name, 'voucher_date'):
            conditions.append("voucher_date <= %s")
            params.append(END_DATE)
            print(f"  -> Filtering '{table_name}' by End Date <= {END_DATE}")
        elif fk_col:
            subquery_conditions.append("voucher_date <= %s")
            subquery_params.append(END_DATE)
            print(f"  -> Filtering '{table_name}' via {fk_col} for End Date <= {END_DATE}")
        else:
            print(f"  -> Note: '{table_name}' me end date filter apply nahi ho payega (no 'voucher_date'/'{fk_col}' column).")

    # ---- Combine subquery conditions (district+month+date via fk) into one IN(...) ----
    if subquery_conditions and fk_col:
        sub_where = " AND ".join(subquery_conditions)
        conditions.append(f"{fk_col} IN (SELECT sno FROM voucher_wise_summary_report WHERE {sub_where})")
        params += subquery_params

    where_sql = " AND ".join(conditions)
    return where_sql, params


def get_table_data(cursor, table_name):
    """Fetches data for a specific table with district + month filters.
    Uses chunked LIMIT/OFFSET fetching to avoid 'Lost connection' errors
    on very large tables."""
    base_query = f"SELECT * FROM {table_name}"
    where_sql, params = build_where_clause(cursor, table_name)

    if where_sql:
        base_query += f" WHERE {where_sql}"
    else:
        print(f"  -> Fetching all records for '{table_name}' (no filters)")

    # Pehle total count nikalo
    count_query = f"SELECT COUNT(*) FROM {table_name}"
    if where_sql:
        count_query += f" WHERE {where_sql}"
    cursor.execute(count_query, tuple(params))
    total_rows = cursor.fetchone()[0]

    if total_rows == 0:
        print(f"  -> No data found for {table_name}. Skipping.")
        return None, None

    print(f"  -> Total rows to fetch: {total_rows:,}")

    all_rows = []
    columns = None
    offset = 0
    chunk_num = 0

    while offset < total_rows:
        chunk_num += 1
        chunk_query = base_query + f" LIMIT {FETCH_CHUNK_SIZE} OFFSET {offset}"
        cursor.execute(chunk_query, tuple(params))

        if columns is None:
            columns = [desc[0] for desc in cursor.description]

        rows = cursor.fetchall()
        if not rows:
            break

        all_rows.extend(rows)
        offset += len(rows)
        print(f"  -> Fetched chunk {chunk_num}: {offset:,}/{total_rows:,} rows", end="\r")

    print()  # newline after \r progress
    print(f"  -> Fetch complete: {len(all_rows):,} rows fetched for '{table_name}'")
    return columns, all_rows


def district_label():
    """Human readable district label used in filenames."""
    if not DISTRICT_FILTER:
        return "All_Districts"
    if isinstance(DISTRICT_FILTER, str):
        return DISTRICT_FILTER.replace(" ", "_")
    districts = list(DISTRICT_FILTER)
    if len(districts) == 1:
        return districts[0].replace(" ", "_")
    if len(districts) <= 3:
        return "_".join(d.replace(" ", "_") for d in districts)
    return f"Multi_{len(districts)}_Districts"


def month_label():
    """Human readable month label used in filenames."""
    if not MONTH_FILTER:
        return None
    if isinstance(MONTH_FILTER, str):
        return MONTH_FILTER.replace(" ", "_")
    months = list(MONTH_FILTER)
    if len(months) == 1:
        return months[0].replace(" ", "_")
    if len(months) <= 3:
        return "_".join(m.replace(" ", "_") for m in months)
    return f"{len(months)}_Months"


def clean_datetime_cols(df):
    for col in df.columns:
        if isinstance(df[col].dtype, pd.DatetimeTZDtype):
            df[col] = df[col].dt.tz_localize(None)
    return df


def export_to_csv(columns, rows, table_name):
    label_parts = [district_label()]
    if month_label():
        label_parts.append(month_label())
    if START_DATE or END_DATE:
        sd = START_DATE if START_DATE else "Start"
        ed = END_DATE if END_DATE else "End"
        label_parts.append(f"{sd.replace('-', '')}_to_{ed.replace('-', '')}")
    
    filename = f"{table_name}_{'_'.join(label_parts)}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    filename = os.path.join(OUTPUT_DIR, filename)
    with open(filename, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        writer.writerows(rows)
    print(f"[SUCCESS] CSV Saved: {filename}")


def export_to_sql(columns, rows, table_name):
    label_parts = [district_label()]
    if month_label():
        label_parts.append(month_label())
    if START_DATE or END_DATE:
        sd = START_DATE if START_DATE else "Start"
        ed = END_DATE if END_DATE else "End"
        label_parts.append(f"{sd.replace('-', '')}_to_{ed.replace('-', '')}")
        
    filename = f"{table_name}_{'_'.join(label_parts)}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.sql"
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    filename = os.path.join(OUTPUT_DIR, filename)
    with open(filename, 'w', encoding='utf-8') as f:
        f.write(f"-- SQL Export for Table: {table_name}\n")
        f.write(f"-- District Filter: {DISTRICT_FILTER}\n")
        f.write(f"-- Month Filter: {MONTH_FILTER}\n")
        f.write(f"-- Start Date Filter: {START_DATE}\n")
        f.write(f"-- End Date Filter: {END_DATE}\n")
        f.write(f"-- Generated on: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")

        for row in rows:
            formatted_values = []
            for val in row:
                if val is None:
                    formatted_values.append("NULL")
                elif isinstance(val, (int, float)):
                    formatted_values.append(str(val))
                else:
                    escaped_str = str(val).replace("'", "''").replace("\\", "\\\\")
                    formatted_values.append(f"'{escaped_str}'")

            cols_str = ", ".join(columns)
            vals_str = ", ".join(formatted_values)
            f.write(f"INSERT INTO {table_name} ({cols_str}) VALUES ({vals_str});\n")

    print(f"[SUCCESS] SQL Dump Saved: {filename}")


def resolve_tables(cursor):
    if isinstance(TARGET_TABLE, str):
        if TARGET_TABLE.strip().upper() == "ALL":
            cursor.execute("SHOW TABLES")
            tables = [row[0] for row in cursor.fetchall()]
            print(f"Found {len(tables)} tables in database.")
            return tables
        return [TARGET_TABLE.strip()]
    return [t.strip() for t in TARGET_TABLE]


def make_sheet_name(base_name, part_num, total_parts):
    """Excel sheet names max 31 chars. Adds a _N suffix when data is
    split across multiple sheets, trimming the base name if needed."""
    if total_parts == 1:
        return base_name[:31]
    suffix = f"_{part_num}"
    max_base_len = 31 - len(suffix)
    return base_name[:max_base_len] + suffix


def write_table_to_excel(writer, table_name, df):
    """Writes a dataframe to one or more sheets, splitting automatically
    if it exceeds EXCEL_MAX_ROWS_PER_SHEET rows. Returns number of sheets written."""
    total_rows = len(df)
    if total_rows <= EXCEL_MAX_ROWS_PER_SHEET:
        sheet_name = make_sheet_name(table_name, 1, 1)
        df.to_excel(writer, sheet_name=sheet_name, index=False)
        print(f"  -> Added to sheet: '{sheet_name}' ({total_rows:,} rows)")
        return 1

    num_parts = math.ceil(total_rows / EXCEL_MAX_ROWS_PER_SHEET)
    print(f"  -> '{table_name}' has {total_rows:,} rows, exceeds {EXCEL_MAX_ROWS_PER_SHEET:,}/sheet limit. "
          f"Splitting into {num_parts} sheets.")
    for i in range(num_parts):
        start = i * EXCEL_MAX_ROWS_PER_SHEET
        end = start + EXCEL_MAX_ROWS_PER_SHEET
        chunk = df.iloc[start:end]
        sheet_name = make_sheet_name(table_name, i + 1, num_parts)
        chunk.to_excel(writer, sheet_name=sheet_name, index=False)
        print(f"  -> Added to sheet: '{sheet_name}' ({len(chunk):,} rows)")
    return num_parts


def get_formats():
    """Resolves and returns a list of lowercase formats to export."""
    if isinstance(EXPORT_FORMAT, list):
        return [f.strip().lower() for f in EXPORT_FORMAT]
    elif isinstance(EXPORT_FORMAT, str):
        # Allow comma separated formats like "excel, csv, db"
        if ',' in EXPORT_FORMAT:
            return [f.strip().lower() for f in EXPORT_FORMAT.split(',')]
        return [EXPORT_FORMAT.strip().lower()]
    return ["excel"]  # Default fallback


def main():
    print("==================================================")
    print("        DATABASE EXPORT TOOL (CSV/EXCEL/SQL)      ")
    print("==================================================")

    try:
        conn = _connect()
        cursor = conn.cursor()
    except Exception as e:
        print(f"[ERROR] Database connection failed: {e}")
        return

    tables_to_export = resolve_tables(cursor)
    print(f"Targeting {len(tables_to_export)} table(s): {tables_to_export}")
    print(f"District filter: {DISTRICT_FILTER if DISTRICT_FILTER else 'None (all districts)'}")
    print(f"Month filter: {MONTH_FILTER if MONTH_FILTER else 'None (all months)'}")
    print(f"Start Date filter: {START_DATE if START_DATE else 'None (no start date filter)'}")
    print(f"End Date filter: {END_DATE if END_DATE else 'None (no end date filter)'}")

    formats = get_formats()
    print(f"Export formats resolved: {formats}")

    # 1. Initialize excel writer if needed
    excel_writer = None
    excel_filename = None
    if "excel" in formats:
        if not PANDAS_AVAILABLE:
            print("[ERROR] Pandas/openpyxl missing. Cannot export to Excel. "
                  "Install with: pip install pandas openpyxl")
        else:
            label_parts = [district_label()]
            if month_label():
                label_parts.append(month_label())
            if START_DATE or END_DATE:
                sd = START_DATE if START_DATE else "Start"
                ed = END_DATE if END_DATE else "End"
                label_parts.append(f"{sd.replace('-', '')}_to_{ed.replace('-', '')}")
            excel_filename = f"All_Tables_Export_{'_'.join(label_parts)}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
            os.makedirs(OUTPUT_DIR, exist_ok=True)
            excel_filename = os.path.join(OUTPUT_DIR, excel_filename)
            print(f"\n[INFO] Excel export will be saved to: {excel_filename}")

            try:
                import xlsxwriter
                _engine = 'xlsxwriter'
                print("[INFO] Using xlsxwriter engine (fast mode)")
            except ImportError:
                _engine = 'openpyxl'
                print("[INFO] xlsxwriter not found, using openpyxl (slow for large files)")
                print("       Speed ke liye install karein: pip install xlsxwriter")

            excel_writer_kwargs = {"engine": _engine}
            if _engine == 'xlsxwriter':
                excel_writer_kwargs["engine_kwargs"] = {"options": {"strings_to_urls": False}}

            try:
                excel_writer = pd.ExcelWriter(excel_filename, **excel_writer_kwargs)
            except Exception as e:
                print(f"[ERROR] Failed to initialize ExcelWriter: {e}")
                excel_writer = None

    # 2. Initialize sqlite connection if needed
    sqlite_conn = None
    sqlite_cursor = None
    sqlite_filepath = None
    if any(f in formats for f in ["db", "sqlite"]):
        label_parts = [district_label()]
        if month_label():
            label_parts.append(month_label())
        if START_DATE or END_DATE:
            sd = START_DATE if START_DATE else "Start"
            ed = END_DATE if END_DATE else "End"
            label_parts.append(f"{sd.replace('-', '')}_to_{ed.replace('-', '')}")
        sqlite_filename = f"All_Tables_Export_{'_'.join(label_parts)}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        sqlite_filepath = os.path.join(OUTPUT_DIR, sqlite_filename)
        print(f"\n[INFO] SQLite database will be saved to: {sqlite_filepath}")
        try:
            sqlite_conn = sqlite3.connect(sqlite_filepath)
            sqlite_cursor = sqlite_conn.cursor()
        except Exception as e:
            print(f"[ERROR] Failed to connect to SQLite: {e}")
            sqlite_conn = None
            sqlite_cursor = None

    excel_sheets_written = 0
    sqlite_tables_written = 0
    csv_files_written = 0
    sql_files_written = 0

    for table in tables_to_export:
        print(f"\nProcessing Table: {table}")
        try:
            columns, rows = get_table_data(cursor, table)
            if not rows:
                continue

            # --- EXCEL ---
            if excel_writer is not None:
                try:
                    df = pd.DataFrame(rows, columns=columns)
                    df = clean_datetime_cols(df)
                    excel_sheets_written += write_table_to_excel(excel_writer, table, df)
                except Exception as e:
                    print(f"  [ERROR] Excel write failed for {table}: {e}")

            # --- SQLite (db / sqlite) ---
            if sqlite_cursor is not None:
                try:
                    # Get MySQL column types to make a clean schema in SQLite
                    col_types = {}
                    try:
                        cursor.execute(f"DESCRIBE `{table}`")
                        describe_rows = cursor.fetchall()
                        for col_desc in describe_rows:
                            col_name = col_desc[0]
                            col_type_raw = col_desc[1].lower()
                            if 'int' in col_type_raw:
                                col_types[col_name] = "INTEGER"
                            elif 'float' in col_type_raw or 'double' in col_type_raw or 'decimal' in col_type_raw:
                                col_types[col_name] = "REAL"
                            else:
                                col_types[col_name] = "TEXT"
                    except Exception as desc_err:
                        print(f"    [WARNING] Could not DESCRIBE table '{table}', defaulting all columns to TEXT: {desc_err}")

                    col_defs = []
                    for col in columns:
                        sqlite_type = col_types.get(col, "TEXT")
                        col_defs.append(f"`{col}` {sqlite_type}")

                    create_query = f"CREATE TABLE IF NOT EXISTS `{table}` ({', '.join(col_defs)});"
                    sqlite_cursor.execute(create_query)

                    # Preprocess rows to handle datetime, date, and decimal.Decimal types for SQLite compatibility
                    import decimal
                    processed_rows = []
                    for row in rows:
                        new_row = []
                        for val in row:
                            if val is None:
                                new_row.append(None)
                            elif isinstance(val, (datetime, date)):
                                new_row.append(val.isoformat())
                            elif isinstance(val, decimal.Decimal):
                                new_row.append(float(val))
                            else:
                                new_row.append(val)
                        processed_rows.append(tuple(new_row))

                    placeholders = ", ".join(["?"] * len(columns))
                    insert_query = f"INSERT INTO `{table}` ({', '.join([f'`{c}`' for c in columns])}) VALUES ({placeholders})"
                    sqlite_cursor.executemany(insert_query, processed_rows)
                    sqlite_conn.commit()
                    print(f"  -> Added to SQLite: '{table}' ({len(rows):,} rows)")
                    sqlite_tables_written += 1
                except Exception as e:
                    print(f"  [ERROR] SQLite write failed for {table}: {e}")

            # --- CSV ---
            if "csv" in formats:
                try:
                    export_to_csv(columns, rows, table)
                    csv_files_written += 1
                except Exception as e:
                    print(f"  [ERROR] CSV export failed for {table}: {e}")

            # --- SQL ---
            if "sql" in formats:
                try:
                    export_to_sql(columns, rows, table)
                    sql_files_written += 1
                except Exception as e:
                    print(f"  [ERROR] SQL export failed for {table}: {e}")

        except Exception as e:
            print(f"[ERROR] Failed to process table {table}: {e}")

    # 3. Clean up and finalize Excel and SQLite
    if excel_writer is not None:
        try:
            excel_writer.close()
            if excel_sheets_written == 0:
                print("[WARNING] No data was written to any Excel sheet.")
            else:
                print(f"\n[SUCCESS] Excel File Saved: {excel_filename} ({excel_sheets_written} sheets)")
        except Exception as e:
            print(f"[ERROR] Failed to close ExcelWriter: {e}")

    if sqlite_conn is not None:
        try:
            sqlite_conn.close()
            if sqlite_tables_written == 0:
                print("[WARNING] No data was written to SQLite database.")
                if os.path.exists(sqlite_filepath):
                    try:
                        os.remove(sqlite_filepath)
                    except:
                        pass
            else:
                print(f"\n[SUCCESS] SQLite Database Saved: {sqlite_filepath} ({sqlite_tables_written} tables)")
        except Exception as e:
            print(f"[ERROR] Failed to close SQLite connection: {e}")

    # Check for invalid formats
    known_formats = {"excel", "csv", "sql", "db", "sqlite"}
    invalid_formats = [f for f in formats if f not in known_formats]
    if invalid_formats:
        print(f"\n[WARNING] Unknown formats encountered: {invalid_formats}")

    cursor.close()
    conn.close()
    print("\n==================================================")
    print("                 EXPORT COMPLETE                  ")
    print("==================================================")


if __name__ == "__main__":
    main()
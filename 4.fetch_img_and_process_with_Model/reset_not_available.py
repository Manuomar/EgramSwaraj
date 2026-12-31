import os
import sys
import csv
import mysql.connector

import config_pipeline as cfg

def _connect():
    db_config = cfg.DB_CONFIG.copy()
    if hasattr(cfg, 'DATABASE') and cfg.DATABASE:
        db_config['database'] = cfg.DATABASE
    return mysql.connector.connect(**db_config)

def main():
    print("Connecting to database...")
    conn = _connect()
    cursor = conn.cursor()
    
    # --- District Filter (DISTRICT from config) ---
    district_filter = getattr(cfg, 'DISTRICT', None)
    districts = []
    if isinstance(district_filter, list):
        districts = district_filter
    elif isinstance(district_filter, str):
        districts = [district_filter]
        
    # --- Month Filter (RESET_MONTH from config — fetch MONTH se alag) ---
    month_filter = getattr(cfg, 'RESET_MONTH', None)
    months = []
    if isinstance(month_filter, list):
        months = month_filter
    elif isinstance(month_filter, str):
        months = [month_filter]
    
    # --- Status Code Filter (RESET_STATUS_CODES from config) ---
    # RESET_STATUS_CODES = [404]         → sirf 404 wale reset honge
    # RESET_STATUS_CODES = [404, 500]    → 404 ya 500 wale
    # RESET_STATUS_CODES = [404, None]   → 404 aur wo bhi jinme request nahi gayi (NULL)
    # RESET_STATUS_CODES = None          → status code filter nahi lagega
    status_codes_filter = getattr(cfg, 'RESET_STATUS_CODES', None)
    status_codes = []
    has_null_filter = False
    if isinstance(status_codes_filter, list):
        # None ko alag handle karo — MySQL mein NULL IS NULL se check hota hai
        has_null_filter = None in status_codes_filter
        status_codes = [c for c in status_codes_filter if c is not None]
    
    print("=" * 60)
    print("   RESET 'NOT AVAILABLE' RECORDS")
    print("=" * 60)
    print(f"   District Filter     : {districts if districts else 'ALL'}")
    print(f"   Month Filter        : {months if months else 'ALL'}")
    if status_codes_filter is not None:
        sc_display = status_codes[:]
        if has_null_filter:
            sc_display.append('NULL (no request)')
        print(f"   Status Code Filter  : {sc_display}")
    else:
        print(f"   Status Code Filter  : ALL")
    print("=" * 60)
    
    # 1. Find all voucher_sno that are 'Not Available'
    query = f"""
        SELECT r.voucher_sno 
        FROM {cfg.RESULTS_TABLE} r 
        JOIN {cfg.SOURCE_TABLE} s ON r.voucher_sno = s.sno 
        WHERE r.classification = 'Not Available'
    """
    params = []
    
    if districts:
        placeholders = ','.join(['%s'] * len(districts))
        query += f" AND s.district IN ({placeholders})"
        params.extend(districts)
        
    if months:
        placeholders = ','.join(['%s'] * len(months))
        query += f" AND s.month IN ({placeholders})"
        params.extend(months)
    
    # Status code filter — NULL ko special handle karna padega
    if status_codes_filter is not None:
        if status_codes and has_null_filter:
            # e.g. status_code IN (404, 500) OR status_code IS NULL
            placeholders = ','.join(['%s'] * len(status_codes))
            query += f" AND (r.status_code IN ({placeholders}) OR r.status_code IS NULL)"
            params.extend(status_codes)
        elif status_codes and not has_null_filter:
            # e.g. status_code IN (404, 500)
            placeholders = ','.join(['%s'] * len(status_codes))
            query += f" AND r.status_code IN ({placeholders})"
            params.extend(status_codes)
        elif not status_codes and has_null_filter:
            # sirf NULL wale
            query += f" AND r.status_code IS NULL"
        
    cursor.execute(query, tuple(params))
    rows = cursor.fetchall()
    
    if not rows:
        print("\n[OK] No 'Not Available' records found for the given criteria.")
    else:
        snos = [str(row[0]) for row in rows]
        count = len(snos)
        print(f"\n[FOUND] {count} records marked as 'Not Available'.")
        
        confirm = input(f"\nAre you sure you want to reset these {count} records? (yes/no): ").strip().lower()
        if confirm != 'yes':
            print("[CANCELLED] No changes made.")
            cursor.close()
            conn.close()
            return
        
        # 2. Delete from results table
        placeholders = ','.join(['%s'] * count)
        delete_query = f"DELETE FROM {cfg.RESULTS_TABLE} WHERE voucher_sno IN ({placeholders})"
        cursor.execute(delete_query, snos)
        
        # 3. Reset image_classified to 0 in source table
        update_query = f"UPDATE {cfg.SOURCE_TABLE} SET image_classified = 0 WHERE sno IN ({placeholders})"
        cursor.execute(update_query, snos)
        
        conn.commit()
        print(f"[OK] Successfully reset {count} records in database!")
        
    cursor.close()
    conn.close()
    
    # 4. Clean up CSV (agar SAVE_CSV = True hai aur file exist karti hai)
    csv_file = getattr(cfg, 'CSV_FILE', None)
    if csv_file and os.path.exists(csv_file):
        print(f"\n[CSV] Cleaning up CSV file: {csv_file} ...")
        with open(csv_file, 'r', encoding='utf-8') as f:
            reader = list(csv.DictReader(f))
            
        original_count = len(reader)
        cleaned_data = []
        
        for row in reader:
            if row.get('classification') == 'Not Available':
                # district match check
                if districts and row.get('district') not in districts:
                    cleaned_data.append(row)
                    continue
                # month match check
                if months and row.get('month') not in months:
                    cleaned_data.append(row)
                    continue
                # status code match check
                if status_codes_filter is not None:
                    csv_sc = row.get('status_code', '')
                    csv_sc_val = int(csv_sc) if csv_sc and csv_sc.strip().lstrip('-').isdigit() else None
                    if csv_sc_val not in (status_codes + ([None] if has_null_filter else [])):
                        cleaned_data.append(row)
                        continue
                # ye Not Available row match karti hai — skip (remove) karo
                continue
            cleaned_data.append(row)
            
        new_count = len(cleaned_data)
        
        if new_count < original_count:
            headers = reader[0].keys() if reader else []
            with open(csv_file, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=headers)
                writer.writeheader()
                writer.writerows(cleaned_data)
            print(f"[CSV] Removed {original_count - new_count} 'Not Available' rows from CSV.")
        else:
            print("[CSV] No matching 'Not Available' rows found in CSV.")
    
    print("\n[DONE] Reset complete!")

if __name__ == "__main__":
    main()

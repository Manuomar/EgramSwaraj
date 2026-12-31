"""
Voucher_Wise_Summary_Report_fast.py  (STANDALONE VOUCHER-ONLY MODULE)
=======================================================================
Sirf voucher-wise payment data nikalta hai, per village, per month.

Flow (Optimized):
  1. Approved_Action_Plan_Report_DB.getData2()  -> un villages ki list jinka voucher data fetch nahi hua
  2. Villages parallel me process hote hain (global ThreadPoolExecutor).
  3. Har village sequentially apne months aur vouchers fetch karta hai using pooled requests.Session.
  4. Sab data DB queue me jata hai.
  5. Asynchronous DB background thread data ko insert karta hai aur village ko done mark karta hai.
"""

import requests
from bs4 import BeautifulSoup
import re
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
import queue

from mysql_connector import Approved_Action_Plan_Report_DB
from mysql_connector import Voucher_Wise_Summary_Report_DB
from rate_limiter import RateLimiter

import config

# ---------------------------------------------------------
# TUNABLE SETTINGS — edit in config.py, not here
# ---------------------------------------------------------
MAX_WORKERS        = config.VOUCHER_MAX_WORKERS
DETAIL_WORKERS     = config.VOUCHER_DETAIL_WORKERS
REQUEST_TIMEOUT    = config.VOUCHER_REQUEST_TIMEOUT
MAX_RETRIES        = config.VOUCHER_MAX_RETRIES
RETRY_BACKOFF      = config.VOUCHER_RETRY_BACKOFF
INSERT_BATCH_SIZE  = config.VOUCHER_INSERT_BATCH_SIZE
REQUESTS_PER_SECOND = config.VOUCHER_REQUESTS_PER_SEC
BURST              = config.VOUCHER_BURST
_rate_limiter = RateLimiter(rate=REQUESTS_PER_SECOND, burst=BURST)

_thread_local = threading.local()
_detail_executor = None
_success_counter = {"n": 0}
_counter_lock = threading.Lock()

# DB Queue for Background Insertion — bounded to avoid memory buildup
# DB Queue for Background Insertion — bounded to avoid memory buildup
# Items in queue: (village_code, data_list, is_complete, [status])
# Sentinel to stop: None
_db_queue = queue.Queue(maxsize=MAX_WORKERS * 4)

_stats = {"db_saved": 0, "skipped": 0, "empty": 0, "failed": 0}
_stats_lock = threading.Lock()

# New structures for atomic tracking
_village_remaining = {}
_village_failed = {}
_village_lock = threading.Lock()

# Months to pull vouchers for (financial year months, April=4 ... March=3)
MONTHS = config.VOUCHER_MONTHS


def _db_writer_worker():
    """Background thread: batch-drains queue before inserting (300 items at a time)."""
    print("[DB_WORKER] Started DB writer thread.")
    conn = Voucher_Wise_Summary_Report_DB._connect()
    BATCH = 300

    while True:
        # Block until at least one item arrives
        item = _db_queue.get()
        if item is None:
            _db_queue.task_done()
            break

        items = [item]
        # Drain up to BATCH more items without blocking
        while len(items) < BATCH:
            try:
                itm = _db_queue.get_nowait()
                if itm is None:
                    _db_queue.put(None)   # put sentinel back for outer loop
                    break
                items.append(itm)
            except queue.Empty:
                break

        # Split items into data rows + completion signals
        data_to_insert    = []
        complete_villages = []   # village_codes to mark done
        empty_count       = 0
        skipped_count     = 0

        for itm in items:
            if len(itm) == 4:
                vc, data_batch, is_complete, status = itm
            else:
                vc, data_batch, is_complete = itm
                status = "data" if data_batch else "empty"

            data_to_insert.extend(data_batch)
            if is_complete:
                complete_villages.append(vc)
                if status == "skipped":
                    skipped_count += 1
                elif status == "empty" or (not data_batch and status != "data"):
                    empty_count += 1

        try:
            if data_to_insert:
                Voucher_Wise_Summary_Report_DB.insertData(data_to_insert, conn=conn)
                with _stats_lock:
                    _stats["db_saved"] += len(data_to_insert)
            if skipped_count:
                with _stats_lock:
                    _stats["skipped"] += skipped_count
            if empty_count:
                with _stats_lock:
                    _stats["empty"] += empty_count
            for vc in complete_villages:
                Approved_Action_Plan_Report_DB.updateVoucherDetails(vc, conn=conn)
        except Exception as e:
            print(f"[DB_WORKER] BATCH ERROR: {e}")

        for _ in items:
            _db_queue.task_done()

    conn.close()
    print("[DB_WORKER] DB writer thread stopped.")


def _get_session():
    """Returns a thread-local persistent requests.Session with connection pooling."""
    if not hasattr(_thread_local, "session"):
        s = requests.Session()
        s.headers.update({
            "User-Agent": "Mozilla/5.0 (compatible; DataCollector/1.0)"
        })
        adapter = requests.adapters.HTTPAdapter(pool_connections=1, pool_maxsize=1, max_retries=3)
        s.mount('http://', adapter)
        s.mount('https://', adapter)
        _thread_local.session = s
    return _thread_local.session


def _note_success():
    with _counter_lock:
        _success_counter["n"] += 1
        if _success_counter["n"] % 200 == 0:
            _rate_limiter.recover(amount=1.1, ceiling=REQUESTS_PER_SECOND)


def _request_with_retry(method, url, session, **kwargs):
    last_exc = None
    for attempt in range(1, MAX_RETRIES + 1):
        _rate_limiter.acquire()
        try:
            resp = getattr(session, method)(url, timeout=REQUEST_TIMEOUT, **kwargs)

            if resp.status_code in (429, 502, 503, 504):
                _rate_limiter.penalize(penalty_seconds=15 * attempt)
                last_exc = Exception(f"HTTP {resp.status_code} (server busy / rate limited)")
                continue

            resp.raise_for_status()
            _note_success()
            return resp

        except Exception as e:
            last_exc = e
            if "timed out" in str(e).lower() or "timeout" in str(e).lower():
                _rate_limiter.penalize(penalty_seconds=10 * attempt)
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_BACKOFF * attempt)

    print(f"[FAILED] {url} -> {last_exc}")
    return None


def _extractDataSingleDetails(singleUrl, session):
    url = f"https://egramswaraj.gov.in/{singleUrl}"
    response = _request_with_retry("get", url, session)
    if response is None:
        return None

    soup = BeautifulSoup(response.text, "html.parser")
    data = {}

    for li in soup.select("ul.row_listing li"):
        left = li.select_one(".leftDiv")
        right = li.select_one(".rightDiv")
        if left and right:
            key = left.get_text(strip=True).replace(":", "")
            value = right.get_text(" | ", strip=True)
            data[key] = value

    table = soup.find("table", class_="formtable")
    if table:
        rows = table.find_all("tr")
        for row in rows:
            cols = row.find_all("td")
            if len(cols) == 4:
                key1 = cols[0].get_text(strip=True)
                val1 = cols[1].get_text(" | ", strip=True)
                key2 = cols[2].get_text(strip=True)
                val2 = cols[3].get_text(" | ", strip=True)
                if key1:
                    data[key1] = val1
                if key2:
                    data[key2] = val2
            elif len(cols) == 2:
                key = cols[0].get_text(strip=True)
                val = cols[1].get_text(" | ", strip=True)
                if key:
                    data[key] = val

    payments = []
    for row in soup.select("tr[data-ng-repeat]"):
        cols = row.find_all("td")
        if len(cols) == 4:
            payments.append({
                "mode": cols[0].get_text(strip=True),
                "details": cols[1].get_text(" | ", strip=True),
                "name": cols[2].get_text(strip=True),
                "amount": cols[3].get_text(strip=True),
            })
    data["payments"] = payments

    file_link = soup.find("a", onclick=True)
    if file_link:
        data["attached_file_name"] = file_link.get_text(strip=True)
        data["attached_file_href"] = file_link.get("href")
        onclick = file_link.get("onclick")
        match = re.search(r"'(FileRedirect\.jsp[^']+)'", onclick)
        if match:
            data["real_file_url"] = f"https://egramswaraj.gov.in/{match.group(1)}"

    data["voucher_details_url"] = url
    return data


def _extractVoucherList(fyear, planYear, month, row, session):
    url = "https://egramswaraj.gov.in/voucherWiseReport.do"
    payload = {
        "voucherWise": "Y",
        "finYear": planYear,
        "month": month,
        "schemewise": "P",
        "state": config.STATE_CODE,
        "district": row["district_code"],
        "block": row["block_code"],
        "village": row["village_code"],
        "schemeCode": -1,
    }

    response = _request_with_retry("get", url, session, params=payload)
    if response is None:
        return None

    soup = BeautifulSoup(response.text, "html.parser")
    rows = soup.select("table tbody tr")

    hrefs = []
    for row1 in rows:
        cols = row1.find_all("td")
        row_data = []
        for col in cols:
            link = col.find("a")
            if link:
                row_data.append({"text": link.get_text(strip=True), "href": link.get("href")})
            else:
                row_data.append(col.get_text(strip=True))

        if not row_data or row_data[0] == "No Data Found!!":
            continue

        if len(row_data) > 5 and isinstance(row_data[5], dict) and "href" in row_data[5]:
            hrefs.append(row_data[5]["href"])

    return hrefs


def _fetch_voucher_detail(village_code, href):
    """
    PHASE 2 worker: Ek single voucher detail page fetch karta hai.

    ATOMIC: fail-flag set aur remaining decrement ek hi lock section mein
    hota hai — race condition impossible.

    Return: (village_code, detail_or_None)
    """
    session = _get_session()
    detail  = _extractDataSingleDetails(href, session)

    if detail:
        detail["village_code"] = village_code

    # --- ATOMIC SECTION: fail-flag + decrement in ONE lock ---
    with _village_lock:
        if not detail:
            _village_failed[village_code] = True   # set BEFORE decrement
        _village_remaining[village_code] -= 1
        remaining = _village_remaining[village_code]
        is_failed = _village_failed.get(village_code, False)
    # ---------------------------------------------------------

    if not detail:
        with _stats_lock:
            _stats["failed"] += 1

    # Last voucher for this village — send completion signal
    if remaining == 0:
        is_complete = not is_failed
        _db_queue.put((village_code, [detail] if detail else [], is_complete, "data"))
    elif detail:
        # Not last — push data only, no completion signal
        _db_queue.put((village_code, [detail], False, "data"))

    return village_code, detail


def _fetch_month_vouchers(fyear, planYear, month, row):
    """Wrapper for parallel month fetching — uses thread-local session."""
    session = _get_session()
    return month, _extractVoucherList(fyear, planYear, month, row, session)


def process_village(row):
    """Worker: har village ke liye sare months ke voucher URLs collect karo, phir shared pool se fetch."""
    village_code = row["village_code"]
    session      = _get_session()
    fyear        = int(config.FINANCIAL_YEAR)
    planYear     = f"{fyear}-{fyear + 1}"

    all_hrefs            = []
    url_collection_failed = False

    # Parallel month fetching — multiple months hain toh shared detail pool use karo
    if len(MONTHS) > 1:
        month_futs = {
            _detail_executor.submit(_fetch_month_vouchers, fyear, planYear, m, row): m
            for m in MONTHS
        }
        for fut in as_completed(month_futs):
            try:
                month, hrefs = fut.result()
                if hrefs is None:
                    url_collection_failed = True
                    print(f"[WARNING] URL fetch failed: village={village_code}, month={month}. Won't mark done.")
                elif hrefs:
                    all_hrefs.extend(hrefs)
            except Exception as e:
                url_collection_failed = True
                print(f"[ERROR] Month fetch exception: village={village_code}: {e}")
    else:
        for month in MONTHS:
            hrefs = _extractVoucherList(fyear, planYear, month, row, session)
            if hrefs is None:
                url_collection_failed = True
                print(f"[WARNING] URL fetch failed: village={village_code}, month={month}. Won't mark done.")
            elif hrefs:
                all_hrefs.extend(hrefs)

    total_found_on_portal = len(all_hrefs)

    # Filter out already fetched vouchers to run incrementally
    try:
        existing_urls = Voucher_Wise_Summary_Report_DB.getExistingVoucherUrls(village_code=village_code)
        all_hrefs = [h for h in all_hrefs if f"https://egramswaraj.gov.in/{h}" not in existing_urls]
    except Exception as e:
        print(f"[DB WARNING] Failed to fetch existing voucher URLs for village {village_code}: {e}")

    total_vouchers = len(all_hrefs)

    with _village_lock:
        _village_remaining[village_code] = total_vouchers
        _village_failed[village_code]    = url_collection_failed

    if total_vouchers == 0:
        is_complete = not url_collection_failed
        status = "skipped" if total_found_on_portal > 0 else "empty"
        _db_queue.put((village_code, [], is_complete, status))
        return

    # Shared detail pool — no nested ThreadPoolExecutor, sab villages ek pool share karte hain
    detail_futs = [_detail_executor.submit(_fetch_voucher_detail, village_code, h) for h in all_hrefs]
    for f in as_completed(detail_futs):
        try:
            f.result()
        except Exception as e:
            print(f"[ERROR] Voucher fetch exception for village {village_code}: {e}")


def extractData(district_filter=None, limit_blocks=None):
    """
    district_filter: District name string (e.g. 'Agra'), case-insensitive.
                      None = sab districts (poora UP).
    limit_blocks:    Limit pending villages to first N blocks (overrides config.TEST_MODE when passed).
    """
    global _detail_executor

    # Tables ek baar banao scraping se pehle
    Voucher_Wise_Summary_Report_DB.ensureTables()

    data = Approved_Action_Plan_Report_DB.getData2(district_filter=district_filter)
    total_pending = len(data)

    if total_pending == 0:
        try:
            total_all = Approved_Action_Plan_Report_DB.getTotalVillageCount()
        except Exception:
            total_all = 0
        filter_str = f" for filter '{district_filter}'" if district_filter else ""
        print(f"  ✔ [ALREADY FETCHED & COMPLETED] All villages are already fetched and saved in DB{filter_str}! (0 pending)")
        return

    if limit_blocks is None and getattr(config, "TEST_MODE", False):
        limit_blocks = getattr(config, "TEST_BLOCK_LIMIT", 1)

    if limit_blocks:
        selected_blocks = []
        seen_blocks = set()
        for row in data:
            bc = row.get("block_code")
            if bc not in seen_blocks:
                if len(seen_blocks) >= limit_blocks:
                    continue
                seen_blocks.add(bc)
            selected_blocks.append(row)
        data = selected_blocks
        print(f"[TEST MODE] Limiting Voucher fetch to first {len(seen_blocks)} block(s) ({len(data)} villages out of {total_pending} pending)")

    dataSetLen = len(data)

    # Start DB writer thread
    db_thread = threading.Thread(target=_db_writer_worker, daemon=True)
    db_thread.start()

    # Shared detail executor — all villages share this pool for voucher detail + month fetches
    _detail_executor = ThreadPoolExecutor(max_workers=DETAIL_WORKERS)

    print(f"Starting {MAX_WORKERS} village workers + {DETAIL_WORKERS} shared detail workers...")
    
    completed_count = 0
    executor = ThreadPoolExecutor(max_workers=MAX_WORKERS)
    futures = {executor.submit(process_village, row): row for row in data}
    
    for future in as_completed(futures):
        row = futures[future]
        completed_count += 1
        try:
            future.result()
        except Exception as e:
            print(f"[ERROR] Exception processing village {row['village_code']}: {e}")
            with _stats_lock:
                _stats["failed"] += 1

        if completed_count % 100 == 0 or completed_count == dataSetLen:
            with _stats_lock:
                saved   = _stats["db_saved"]
                skipped = _stats["skipped"]
                empty   = _stats["empty"]
                failed  = _stats["failed"]
            print(
                f"[PROGRESS] Villages: {completed_count}/{dataSetLen} | "
                f"Vouchers Saved: {saved:,} | Skipped: {skipped} | Empty: {empty} | Failed: {failed}"
            )

    executor.shutdown(wait=True)
    _detail_executor.shutdown(wait=True)

    # Stop DB writer thread
    print("All villages scraped. Waiting for DB queue to flush...")
    _db_queue.put(None)
    db_thread.join()

    with _stats_lock:
        print(
            f"\n[DONE] Voucher-Wise Summary finished."
            f" Villages={dataSetLen} | Vouchers Saved={_stats['db_saved']:,}"
            f" | Skipped={_stats['skipped']} | Empty={_stats['empty']} | Failed={_stats['failed']}"
        )



if __name__ == "__main__":
    try:
        extractData(district_filter=config.DISTRICT_FILTER)
    except KeyboardInterrupt:
        print("\n[STOP] Script forcefully interrupted by user! Exiting immediately...")
        import os
        os._exit(1)


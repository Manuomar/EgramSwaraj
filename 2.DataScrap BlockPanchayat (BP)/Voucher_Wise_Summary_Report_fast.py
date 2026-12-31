"""
Voucher_Wise_Summary_Report_fast.py  (BLOCK PANCHAYAT VERSION — FAST ARCHITECTURE)
===================================================================================
Block Panchayat voucher-wise payment data scraper.

Optimized:
  - Global ThreadPoolExecutor (workers configured in config.py)
  - Persistent connection pooling (HTTPAdapter)
  - Asynchronous DB queue for non-blocking inserts & consumer batching
  - Atomic per-block completion tracking for crash-safe resume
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
MAX_WORKERS         = config.VOUCHER_MAX_WORKERS
REQUEST_TIMEOUT     = config.VOUCHER_REQUEST_TIMEOUT
MAX_RETRIES         = config.VOUCHER_MAX_RETRIES
RETRY_BACKOFF       = config.VOUCHER_RETRY_BACKOFF
INSERT_BATCH_SIZE   = config.VOUCHER_INSERT_BATCH_SIZE
REQUESTS_PER_SECOND = config.VOUCHER_REQUESTS_PER_SEC
BURST               = config.VOUCHER_BURST

# Rate Limiter + Thread Local Session
_rate_limiter = RateLimiter(rate=REQUESTS_PER_SECOND, burst=BURST)
_thread_local = threading.local()
_success_counter = {"n": 0}
_counter_lock = threading.Lock()

# Bounded queue for background DB worker
# Items: (block_code, data_list, is_complete, [status])
_db_queue = queue.Queue(maxsize=MAX_WORKERS * 4)

_stats = {"db_saved": 0, "skipped": 0, "empty": 0, "failed": 0}
_stats_lock = threading.Lock()

# Per-block completion tracking
_block_remaining = {}   # block_code -> int
_block_failed    = {}   # block_code -> bool
_block_lock      = threading.Lock()

# Months to pull vouchers for
MONTHS = config.VOUCHER_MONTHS


# ---------------------------------------------------------
# DB Writer Thread
# ---------------------------------------------------------
def _db_writer_worker():
    """Background thread: batch-drains queue before inserting (300 items at a time)."""
    print("[DB_WORKER] Started Block Panchayat DB writer thread.")
    conn = Voucher_Wise_Summary_Report_DB._connect()
    BATCH = 300

    while True:
        item = _db_queue.get()
        if item is None:
            _db_queue.task_done()
            break

        items = [item]
        while len(items) < BATCH:
            try:
                itm = _db_queue.get_nowait()
                if itm is None:
                    _db_queue.put(None)
                    break
                items.append(itm)
            except queue.Empty:
                break

        data_to_insert  = []
        complete_blocks = []
        empty_count     = 0
        skipped_count   = 0

        for itm in items:
            if len(itm) == 4:
                b_code, data_batch, is_complete, status = itm
            else:
                b_code, data_batch, is_complete = itm
                status = "data" if data_batch else "empty"

            data_to_insert.extend(data_batch)
            if is_complete:
                complete_blocks.append(b_code)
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
            for b_code in complete_blocks:
                Approved_Action_Plan_Report_DB.updateVoucherDetails(b_code, conn=conn)
        except Exception as e:
            print(f"[DB_WORKER] BATCH ERROR: {e}")

        for _ in items:
            _db_queue.task_done()

    conn.close()
    print("[DB_WORKER] DB writer thread stopped.")


# ---------------------------------------------------------
# HTTP Helpers
# ---------------------------------------------------------
def _get_session():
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
            if resp.status_code in (429, 503):
                _rate_limiter.penalize(penalty_seconds=15 * attempt)
                last_exc = Exception(f"HTTP {resp.status_code} (rate limited)")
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


# ---------------------------------------------------------
# Scraping Logic
# ---------------------------------------------------------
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


def _extractVoucherList(planYear, month, state, d_code, b_code, schemeCode, session):
    url = "https://egramswaraj.gov.in/voucherWiseReport.do"
    payload = {
        "voucherWise": "Y",
        "finYear": planYear,
        "month": month,
        "schemewise": "P",
        "state": state,
        "district": d_code,
        "block": b_code,
        "schemeCode": schemeCode,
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


def _fetch_voucher_detail(block_code, d_code, href):
    session = _get_session()
    detail  = _extractDataSingleDetails(href, session)

    if detail:
        detail["block_code"] = block_code
        detail["district_code"] = d_code

    with _block_lock:
        if not detail:
            _block_failed[block_code] = True
        _block_remaining[block_code] -= 1
        remaining = _block_remaining[block_code]
        is_failed = _block_failed.get(block_code, False)

    if not detail:
        with _stats_lock:
            _stats["failed"] += 1

    if remaining == 0:
        is_complete = not is_failed
        _db_queue.put((block_code, [detail] if detail else [], is_complete, "data"))
    elif detail:
        _db_queue.put((block_code, [detail], False, "data"))

    return block_code, detail


def process_block(row):
    d_code = row["district_code"]
    b_code = row["block_code"]
    b_name = row["block"]
    session = _get_session()
    fyear = int(config.FINANCIAL_YEAR)
    planYear = f"{fyear}-{fyear + 1}"
    state = config.STATE_CODE
    schemeCode = -1

    all_hrefs = []
    url_collection_failed = False

    for month in MONTHS:
        hrefs = _extractVoucherList(planYear, month, state, d_code, b_code, schemeCode, session)
        if hrefs is None:
            url_collection_failed = True
            print(f"[WARNING] URL fetch failed: block={b_name} ({b_code}), month={month}. Won't mark done.")
        elif hrefs:
            all_hrefs.extend(hrefs)

    total_found_on_portal = len(all_hrefs)

    # Filter out already fetched vouchers to run incrementally
    try:
        existing_urls = Voucher_Wise_Summary_Report_DB.getExistingVoucherUrls(block_code=b_code)
        all_hrefs = [h for h in all_hrefs if f"https://egramswaraj.gov.in/{h}" not in existing_urls]
    except Exception as e:
        print(f"[DB WARNING] Failed to fetch existing voucher URLs for {b_name}: {e}")

    total_vouchers = len(all_hrefs)

    with _block_lock:
        _block_remaining[b_code] = total_vouchers
        _block_failed[b_code]    = url_collection_failed

    if total_vouchers == 0:
        is_complete = not url_collection_failed
        status = "skipped" if total_found_on_portal > 0 else "empty"
        _db_queue.put((b_code, [], is_complete, status))
        return

    with ThreadPoolExecutor(max_workers=5) as inner:
        futs = [inner.submit(_fetch_voucher_detail, b_code, d_code, h) for h in all_hrefs]
        for f in as_completed(futs):
            try:
                f.result()
            except Exception as e:
                print(f"[ERROR] Voucher fetch exception for block {b_name} ({b_code}): {e}")


def extractData(district_filter=None, limit_blocks=None):
    Voucher_Wise_Summary_Report_DB.ensureTables()

    data = Approved_Action_Plan_Report_DB.getData2(district_filter=district_filter)
    total_pending = len(data)

    if total_pending == 0:
        try:
            total_all = Approved_Action_Plan_Report_DB.getTotalBlockCount()
        except Exception:
            total_all = 826
        filter_str = f" for filter '{district_filter}'" if district_filter else ""
        print(f"  ✔ [ALREADY FETCHED & COMPLETED] All {total_all} blocks are already fetched and saved in DB{filter_str}! (0 pending)")
        return

    if limit_blocks is None and getattr(config, "TEST_MODE", False):
        limit_blocks = getattr(config, "TEST_BLOCK_LIMIT", 1)

    if limit_blocks:
        data = data[:limit_blocks]
        print(f"[TEST MODE] Limiting Voucher fetch to first {len(data)} block(s) (out of {total_pending} pending)")

    total_blocks = len(data)

    try:
        total_all = Approved_Action_Plan_Report_DB.getTotalBlockCount()
    except Exception:
        total_all = total_blocks

    already_done = max(0, total_all - total_blocks)

    if district_filter:
        print(f"[DISTRICT FILTER] '{district_filter}' -> {total_blocks} pending blocks")
    else:
        print(f"Voucher-Wise Summary (Block Panchayat): {total_blocks} pending blocks")

    db_thread = threading.Thread(target=_db_writer_worker, daemon=True)
    db_thread.start()

    completed_count = 0
    executor = ThreadPoolExecutor(max_workers=MAX_WORKERS)
    futures = {executor.submit(process_block, row): row for row in data}

    for future in as_completed(futures):
        row = futures[future]
        completed_count += 1
        b_name = row.get("block", "Unknown")
        b_code = row.get("block_code", 0)
        curr_block_num = already_done + completed_count

        try:
            future.result()
        except Exception as e:
            print(f"[ERROR] Exception processing block {b_name} ({b_code}): {e}")
            with _stats_lock:
                _stats["failed"] += 1

        with _stats_lock:
            saved   = _stats["db_saved"]
            skipped = _stats["skipped"]
            empty   = _stats["empty"]
            failed  = _stats["failed"]
        print(
            f"[Block {completed_count}/{total_blocks}] Finished {b_name} ({b_code}) | "
            f"Vouchers Saved: {saved:,} | Skipped: {skipped} | Empty: {empty} | Failed: {failed}"
        )

    executor.shutdown(wait=True)

    print("\nAll blocks scraped. Waiting for DB queue to flush...")
    _db_queue.put(None)
    db_thread.join()

    with _stats_lock:
        print(
            f"\n[DONE] Voucher-Wise Summary (Block Panchayat) finished."
            f" Blocks={total_blocks} | Vouchers Saved={_stats['db_saved']:,}"
            f" | Skipped={_stats['skipped']} | Empty={_stats['empty']} | Failed={_stats['failed']}"
        )


if __name__ == "__main__":
    try:
        extractData(district_filter=config.DISTRICT_FILTER)
    except KeyboardInterrupt:
        print("\n[STOP] Script forcefully interrupted by user! Exiting immediately...")
        import os
        os._exit(1)

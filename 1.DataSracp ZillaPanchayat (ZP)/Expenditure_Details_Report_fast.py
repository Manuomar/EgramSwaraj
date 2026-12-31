"""
Expenditure_Details_Report_fast.py  (ZILLA PANCHAYAT VERSION — FAST ARCHITECTURE)
===================================================================================
Fetches Expenditure Details section directly from egramswaraj View Activity Details API.

Optimized:
  - Global ThreadPoolExecutor
  - Persistent connection pooling (HTTPAdapter)
  - Asynchronous DB queue for non-blocking inserts
"""

import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
import queue

import requests
from bs4 import BeautifulSoup

from mysql_connector import Voucher_Wise_Summary_Report_DB
from mysql_connector import Expenditure_Details_Report_DB
from rate_limiter import RateLimiter
import config

# ---------------------------------------------------------
# TUNABLE SETTINGS — edit in config.py, not here
# ---------------------------------------------------------
MAX_WORKERS        = config.EXPENDITURE_MAX_WORKERS
REQUEST_TIMEOUT    = config.EXPENDITURE_REQUEST_TIMEOUT
MAX_RETRIES        = config.EXPENDITURE_MAX_RETRIES
RETRY_BACKOFF      = config.EXPENDITURE_RETRY_BACKOFF
REQUESTS_PER_SECOND = config.EXPENDITURE_REQUESTS_PER_SEC
BURST              = config.EXPENDITURE_BURST
INSERT_BATCH_SIZE  = config.EXPENDITURE_INSERT_BATCH_SIZE

# ---------------------------------------------------------
# Shared rate limiter + per-thread session
# ---------------------------------------------------------
_rate_limiter = RateLimiter(rate=REQUESTS_PER_SECOND, burst=BURST)
_thread_local = threading.local()
_success_counter = {"n": 0}
_counter_lock = threading.Lock()

_db_queue = queue.Queue(maxsize=MAX_WORKERS * 4)

_stats = {"db_saved": 0, "empty": 0, "failed": 0}
_stats_lock = threading.Lock()


def _db_writer_worker():
    """Background thread to handle MySQL inserts asynchronously in bulk."""
    print("[DB_WORKER] Started Expenditure Zilla Panchayat DB writer thread.")
    conn = Voucher_Wise_Summary_Report_DB._connect()
    batch_size = INSERT_BATCH_SIZE  # config.EXPENDITURE_INSERT_BATCH_SIZE se aata hai

    while True:
        items = []
        item = _db_queue.get()
        if item is None:
            _db_queue.task_done()
            break
        items.append(item)

        while len(items) < batch_size:
            try:
                itm = _db_queue.get_nowait()
                if itm is None:
                    _db_queue.put(None)
                    break
                items.append(itm)
            except queue.Empty:
                break

        valid_rows = []
        activity_codes_has_data = []
        activity_codes_empty = []
        db_saved_count = 0
        empty_count = 0

        for itm in items:
            activity_code, activity_data, is_empty = itm
            if activity_data is not None:
                rows = activity_data.get("Expenditure Details", [])
                if rows and not is_empty:
                    activity_codes_has_data.append(activity_code)
                    valid_rows.extend(rows)
                    db_saved_count += len(rows)
                else:
                    activity_codes_empty.append(activity_code)
                    empty_count += 1

        try:
            if valid_rows:
                Expenditure_Details_Report_DB.insertDataBatch(valid_rows, conn=conn)
            if activity_codes_has_data:
                Voucher_Wise_Summary_Report_DB.updateExpenditureDetailsFetchedBatch(activity_codes_has_data, status=1, conn=conn)
            if activity_codes_empty:
                Voucher_Wise_Summary_Report_DB.updateExpenditureDetailsFetchedBatch(activity_codes_empty, status=2, conn=conn)

            with _stats_lock:
                _stats["db_saved"] += db_saved_count
                _stats["empty"] += empty_count
        except Exception as e:
            print(f"[DB_WORKER] BATCH ERROR: {e}")

        for _ in items:
            _db_queue.task_done()

    conn.close()
    print("[DB_WORKER] DB writer thread stopped.")


def _get_session():
    if not hasattr(_thread_local, "session"):
        s = requests.Session()
        s.headers.update({"User-Agent": "Mozilla/5.0 (compatible; DataCollector/1.0)"})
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

    print(f"[FAILED] {method.upper()} {url} -> {last_exc}")
    return None


def _table_to_json(table, section_name=None):
    headers = []
    thead = table.find("thead")
    if thead:
        headers = [th.get_text(strip=True) for th in thead.find_all("th")]
    else:
        first_row = table.find("tr")
        if first_row:
            headers = [td.get_text(strip=True) for td in first_row.find_all(["td", "th"])]

    tbody = table.find("tbody")
    rows = tbody.find_all("tr") if tbody else table.find_all("tr")[1:]

    table_data = []
    for row in rows:
        cells = row.find_all(["td", "th"])
        if not cells:
            continue
        row_data = {}
        for i, cell in enumerate(cells):
            key = headers[i] if i < len(headers) else f"Column{i+1}"
            text = cell.get_text(separator=" ", strip=True)
            row_data[key] = text

        if any(row_data.values()):
            table_data.append(row_data)

    return table_data


def _extractExpenditureData(activity_code, session):
    url = "https://egramswaraj.gov.in/getViewActivityDetailsReport.do"
    payload = {
        "workType": "1",
        "activityCd": activity_code,
        "assetCd": "",
        "captchaAnswer": "",
    }

    response = _request_with_retry("post", url, session, data=payload)
    if response is None:
        return None

    soup = BeautifulSoup(response.text, "html.parser")
    section = soup.find("section", class_="main-reports")
    cards = section.find_all("div", class_="card") if section else []

    expenditure_data = {"Expenditure Details": []}

    for card in cards:
        button = card.find("button", class_="btn-link")
        section_name = button.get_text(strip=True) if button else ""

        if "Expenditure Details" in section_name:
            tables = card.find_all("table")
            for table in tables:
                parsed_table = _table_to_json(table, section_name=section_name)
                expenditure_data["Expenditure Details"].extend(parsed_table)
            break

    return expenditure_data


def _processActivity(row):
    activity_code = row["activity_code"]
    plan_code = row["plan_code"]
    district_code = row.get("district_code") or 0
    session = _get_session()

    try:
        activityData = _extractExpenditureData(activity_code, session)
        if activityData is None:
            with _stats_lock:
                _stats["failed"] += 1
            _db_queue.put((activity_code, None, False))
            return activity_code

        rows = activityData.get("Expenditure Details", [])
        if rows:
            for item in rows:
                item["district_code"] = district_code
                item["plan_code"] = plan_code
                item["activity_code"] = activity_code

        is_empty = not rows
        _db_queue.put((activity_code, activityData, is_empty))
        return activity_code

    except Exception as e:
        print(f"[ERROR] expenditure_activity={activity_code} -> {e}")
        with _stats_lock:
            _stats["failed"] += 1
        _db_queue.put((activity_code, None, False))
        return activity_code


def extractData(district_filter=None):
    Expenditure_Details_Report_DB.ensureTable()

    if getattr(config, "FORCE_EXPENDITURE_UPDATE", False):
        print("[EXPENDITURE] FORCE_EXPENDITURE_UPDATE is True: Resetting expenditure status to re-fetch...")
        Voucher_Wise_Summary_Report_DB.resetExpenditureDetailsFetched(district_filter=district_filter)

    data = Voucher_Wise_Summary_Report_DB.getExpenditurePendingActivities(district_filter=district_filter)
    total = len(data)

    if total == 0:
        try:
            total_all = Voucher_Wise_Summary_Report_DB.getTotalExpenditureActivityCount(district_filter=district_filter)
        except Exception:
            total_all = 0
        filter_str = f" for filter '{district_filter}'" if district_filter else ""
        print(f"  ✔ [ALREADY FETCHED & COMPLETED] All {total_all} activities are already fetched and saved in DB{filter_str}! (0 pending)")
        return

    try:
        total_all = Voucher_Wise_Summary_Report_DB.getTotalExpenditureActivityCount(district_filter=district_filter)
    except Exception:
        total_all = total

    already_done = max(0, total_all - total)

    if district_filter:
        print(f"[DISTRICT FILTER] '{district_filter}' -> {total} pending activities (out of {total_all} total)")
    else:
        print(f"Expenditure Details (Zilla Panchayat): {total} pending activities ({already_done} already done out of {total_all} total)")

    db_thread = threading.Thread(target=_db_writer_worker, daemon=True)
    db_thread.start()

    done = 0
    executor = ThreadPoolExecutor(max_workers=MAX_WORKERS)
    futures = {executor.submit(_processActivity, row): row for row in data}

    try:
        for future in as_completed(futures):
            done += 1
            try:
                future.result()
            except Exception as e:
                print(f"[ERROR] Worker exception -> {e}")

            if done % 10 == 0 or done == total:
                with _stats_lock:
                    saved  = _stats["db_saved"]
                    empty  = _stats["empty"]
                    failed = _stats["failed"]
                curr_act = already_done + done
                print(
                    f"[Activity {curr_act}/{total_all}] Scraped {done}/{total} pending | "
                    f"DB Rows Saved: {saved} | Empty: {empty} | Failed: {failed}"
                )
    except KeyboardInterrupt:
        print("\n\n[STOP] KeyboardInterrupt caught! Force exiting cleanly...")
        executor.shutdown(wait=False, cancel_futures=True)
        import os
        os._exit(1)

    executor.shutdown(wait=True)

    print("All activities scraped. Waiting for DB queue to flush...")
    _db_queue.put(None)
    db_thread.join()

    with _stats_lock:
        print(
            f"\n[DONE] Expenditure Details (Zilla Panchayat) finished."
            f" Total={total} | DB Rows Saved={_stats['db_saved']}"
            f" | Empty={_stats['empty']} | Failed={_stats['failed']}"
        )


if __name__ == "__main__":
    try:
        extractData(config.DISTRICT_FILTER)
    except KeyboardInterrupt:
        print("\n[STOP] Script forcefully interrupted by user! Exiting immediately...")
        import os
        os._exit(1)

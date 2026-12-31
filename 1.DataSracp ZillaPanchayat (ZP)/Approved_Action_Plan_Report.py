import requests
from bs4 import BeautifulSoup
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from mysql_connector import Approved_Action_Plan_Report_DB
from rate_limiter import RateLimiter
import config

MAX_WORKERS = getattr(config, "PHOTO_MAX_WORKERS", config.MAX_WORKERS)

_rate_limiter = RateLimiter(rate=8.0, burst=8)
_thread_local = threading.local()


def _get_session():
    if not hasattr(_thread_local, "session"):
        s = requests.Session()
        s.headers.update({"User-Agent": "Mozilla/5.0 (compatible; DataCollector/1.0)"})
        _thread_local.session = s
    return _thread_local.session


def _post_with_retry(session, url, data, max_retries=4, timeout=30):
    last_exc = None
    for attempt in range(1, max_retries + 1):
        _rate_limiter.acquire()
        try:
            resp = session.post(url, data=data, timeout=timeout)
            if resp.status_code in (429, 503):
                _rate_limiter.penalize(penalty_seconds=15 * attempt)
                last_exc = Exception(f"HTTP {resp.status_code} (rate limited)")
                continue
            resp.raise_for_status()
            return resp
        except Exception as e:
            last_exc = e
            if attempt < max_retries:
                time.sleep(2 * attempt)
    print(f"[FAILED] POST {url} -> {last_exc}")
    return None


def _extractBlockLevelData():
    url = "https://egramswaraj.gov.in/approveActionPlanData.do"

    payload = {
        "state_code": config.STATE_CODE,
        "plan_year": getattr(config, "DISTRICT_FETCH_YEAR", config.FINANCIAL_YEAR),
        "status_Level": "3",
        "accordionflg": "3",
    }

    session = _get_session()
    response = _post_with_retry(session, url, payload)
    if response is None:
        return []

    soup = BeautifulSoup(response.text, "html.parser")

    table = soup.find("table", id="statewise-report")
    if not table:
        return []
    rows = table.find_all("tr")[2:]  # Skip header rows

    data = []
    for row in rows:
        cols = row.find_all("td")
        if len(cols) < 6:
            continue

        onclick_attr = cols[5].find("a")["onclick"]

        match = re.search(
            r"getgpreport\('(\d+)',(\d+),'(\d+)','(\d+)','(\d+)',(\d+)\)", onclick_attr
        )
        if match:
            (
                state_code,
                status_code,
                year,
                district_code,
                block_code,
                local_body_typ_cd,
            ) = match.groups()

            row_data = {
                "s_no": cols[0].get_text(strip=True),
                "district_panchayat": cols[1].get_text(strip=True),
                "block_panchayat": cols[2].get_text(strip=True),
                "main_plan_approved": cols[3].get_text(strip=True),
                "supplementary_plan_approved": cols[4].get_text(strip=True),
                "total_approved": cols[5].get_text(strip=True),
                "state_code": state_code,
                "status_Level": status_code,
                "plan_year": year,
                "zp_code": district_code,
                "bp_code": block_code,
                "local_body_typ_cd": local_body_typ_cd,
            }

            data.append(row_data)

    return data


def extractAndInsertData(district_filter=None, limit_districts=None):
    """
    Fetches block list, extracts unique districts, and inserts them into DB.
    district_filter: District name string, list of strings, or None.
                     Case-insensitive exact/word-prefix match.
    limit_districts: Limit to first N districts (overrides config.TEST_MODE when passed).
    """
    blockDataSet = _extractBlockLevelData()

    if district_filter:
        before = len(blockDataSet)
        districts_list = [district_filter.strip().lower()] if isinstance(district_filter, str) else [d.strip().lower() for d in district_filter]
        
        def _match_dist(b_name):
            d_name = b_name.strip().lower()
            return any(d_name == f or d_name.startswith(f + " ") for f in districts_list)

        blockDataSet = [b for b in blockDataSet if _match_dist(b["district_panchayat"])]
        print(f"[DISTRICT FILTER] '{district_filter}' -> {len(blockDataSet)} blocks (out of {before} total)")

    districts_map = {}
    for blockRow in blockDataSet:
        d_code = blockRow["zp_code"]
        if d_code not in districts_map:
            districts_map[d_code] = {
                "plan_year": blockRow["plan_year"],
                "district": blockRow["district_panchayat"],
                "district_code": blockRow["zp_code"]
            }
            
    unique_districts = list(districts_map.values())

    if limit_districts is None and getattr(config, "TEST_MODE", False):
        limit_districts = getattr(config, "TEST_BLOCK_LIMIT", 1)

    if limit_districts:
        before_limit = len(unique_districts)
        unique_districts = unique_districts[:limit_districts]
        print(f"[TEST MODE] Limiting Step 1 to first {len(unique_districts)} district(s) (out of {before_limit} found)")

    total = len(unique_districts)
    print(f"Found {total} unique districts. Inserting into database...")

    if unique_districts:
        Approved_Action_Plan_Report_DB.insertData(unique_districts)

    print(f"Done. Inserted {total} district rows.")

if __name__ == "__main__":
    extractAndInsertData(config.DISTRICT_FILTER)

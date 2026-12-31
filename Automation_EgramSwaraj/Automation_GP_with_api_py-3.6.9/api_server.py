"""
api_server.py — EGRAMSWARAJ VOUCHER MATCHING & ENRICHMENT API
=============================================================
FastAPI server that matches incoming voucher batches against the
`report_invoice_classification` table in the active database.

Input Payload format:
{
  "rows": [
    {
      "sno": "103727133",
      "financial_year": "2026-2027",
      "village_code": "42769",
      "voucher_date": "2026-07-01 00:00:00",
      "voucher_number": "5THSFC/2026-27/P/11",
      "vendor_name": "rup kishor #47lakhan lal vard no 13",
      "vendor_amount": "500",
      "voucher_id": "1196727"
    }
  ]
}

Matching keys:
  - village_code
  - voucher_date (normalized to YYYY-MM-DD)
  - voucher_number
  - vendor_amount (normalized int/decimal)
  - voucher_id (or voucherID from voucher_details_url)
  - vendor_name (used to disambiguate vendor payments)

Response Payload format:
{
  "matched": [
    {
      "sno": "103727133",
      "financial_year": "2026-2027",
      "village_code": "42769",
      "voucher_date": "2026-07-01 00:00:00",
      "voucher_number": "5THSFC/2026-27/P/11",
      "vendor_name": "rup kishor #47lakhan lal vard no 13",
      "vendor_amount": "500",
      "voucher_id": "1196727",
      "activity_code": "126087573",
      "activity_financial_year": "2026-2027",
      "classification": "Bill",
      "confidence": "88.53",
      "file_url": "https://egramswaraj.gov.in/FileRedirect.jsp?FD=Vouchers/PV/9&name=...",
      "voucher_details_url": "https://egramswaraj.gov.in/paymentVoucherDetail.do?...",
      "asset_type": "Immovable",
      "asset_category": "Water Sources & Structures",
      "asset_sub_category": "Hand pump",
      "focus_area": "Drinking Water",
      "work_type": "Maintenance",
      "activity_name": "HANDPUMP MARAMMAT KARYA (TEST)",
      "activity_description": "GP ME HANDPUMP MARAMMAT KARYA",
      "activity_type": "Community Works",
      "activity_status": "WORK ONGOING",
      "asset_unit_type": "Number",
      "no_of_asset": 2,
      "physical_location_of_asset": "Test Village D(601004)",
      "is_handpump_maintenance": 1,
      "is_lighting_asset": 0
    }
  ],
  "unmatched": [ ... ]
}

Usage:
    python api_server.py                 # Run on port 8000
    python run_master.py --api           # Run via master orchestrator
"""

import os
import sys
import re
from typing import List, Dict, Any, Optional
from datetime import datetime

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
import uvicorn
import mysql.connector

# Ensure root directory is on path
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import master_config as cfg

# ---------------------------------------------------------------------
# FASTAPI APP INITIALIZATION WITH PRODUCTION / PUBLIC URL SUPPORT
# ---------------------------------------------------------------------
api_port = getattr(cfg, "API_PORT", 8000)
base_url = getattr(cfg, "API_BASE_URL", f"http://localhost:{api_port}").rstrip("/")
cors_origins = getattr(cfg, "API_CORS_ORIGINS", ["*"])

# Configure OpenAPI servers list so Swagger UI points to live domain
openapi_servers = [
    {"url": base_url, "description": "Active Production Server"}
]
if "localhost" not in base_url and "127.0.0.1" not in base_url:
    openapi_servers.append({"url": f"http://localhost:{api_port}", "description": "Localhost Dev Server"})

app = FastAPI(
    title="eGramSwaraj Voucher Matching API",
    description="Match incoming vouchers against report_invoice_classification table to retrieve image classification, activity codes, and file URLs.",
    version="1.0.0",
    servers=openapi_servers
)

# Enable CORS for frontend/client integration
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------
# REQUEST & RESPONSE MODELS
# ---------------------------------------------------------------------
class MatchRequest(BaseModel):
    rows: List[Dict[str, Any]] = Field(
        ...,
        description="List of voucher row objects to match",
        example=[
            {
                "sno": "103727133",
                "financial_year": "2026-2027",
                "village_code": "42769",
                "voucher_date": "2026-07-01 00:00:00",
                "voucher_number": "5THSFC/2026-27/P/11",
                "vendor_name": "rup kishor #47lakhan lal vard no 13",
                "vendor_amount": "500",
                "voucher_id": "1196727"
            }
        ]
    )


class MatchResponse(BaseModel):
    matched: List[Dict[str, Any]]
    unmatched: List[Dict[str, Any]]


# ---------------------------------------------------------------------
# HELPER FUNCTIONS FOR NORMALIZATION
# ---------------------------------------------------------------------
def _normalize_date(raw_date: Any) -> Optional[str]:
    """Normalize various date formats into standard YYYY-MM-DD string."""
    if not raw_date:
        return None
    s = str(raw_date).strip()
    # If datetime object or contains time
    if " " in s:
        s = s.split()[0]
    
    # Check YYYY-MM-DD or YYYY/MM/DD
    m_iso = re.search(r'(\d{4})[/-](\d{1,2})[/-](\d{1,2})', s)
    if m_iso:
        return f"{m_iso.group(1)}-{m_iso.group(2).zfill(2)}-{m_iso.group(3).zfill(2)}"
    
    # Check DD-MM-YYYY or DD/MM/YYYY
    m_dmy = re.search(r'(\d{1,2})[/-](\d{1,2})[/-](\d{4})', s)
    if m_dmy:
        return f"{m_dmy.group(3)}-{m_dmy.group(2).zfill(2)}-{m_dmy.group(1).zfill(2)}"
    
    return s


def _normalize_amount(raw_amount: Any) -> Optional[int]:
    """Convert amount string/float to integer for matching."""
    if raw_amount is None:
        return None
    s = str(raw_amount).replace(",", "").replace("₹", "").replace("Rs.", "").strip()
    try:
        return int(round(float(s)))
    except (ValueError, TypeError):
        return None


def _normalize_text(text: Any) -> str:
    """Normalize text for case-insensitive and whitespace-clean comparison."""
    if not text:
        return ""
    # Remove extra spaces and punctuation for comparison
    return re.sub(r'[^a-zA-Z0-9]', '', str(text).lower())


def _extract_voucher_id(row: Dict[str, Any]) -> str:
    """Extract voucher_id from row or fallback from details URL."""
    v_id = row.get("voucher_id")
    if v_id:
        return str(v_id).strip()
    v_url = row.get("voucher_details_url", "")
    if v_url:
        m = re.search(r'[?&]voucherID=([^&#]+)', v_url, re.IGNORECASE)
        if m:
            return m.group(1).strip()
    return ""


def _get_db_connection():
    """Create a new database connection pointing to active DB."""
    cfg_copy = cfg.DB_CONFIG.copy()
    cfg_copy["database"] = cfg.DATABASE
    return mysql.connector.connect(**cfg_copy)


# ---------------------------------------------------------------------
# CORE MATCHING LOGIC
# ---------------------------------------------------------------------
def match_vouchers_batch(rows: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """
    Match incoming rows against `report_invoice_classification`.
    
    Search keys used:
      1. village_code
      2. voucher_date
      3. voucher_number
      4. vendor_amount
      5. voucher_id
      6. vendor_name (to verify vendor payments within same voucher)
    """
    if not rows:
        return {"matched": [], "unmatched": []}

    conn = _get_db_connection()
    cursor = conn.cursor(dictionary=True)

    matched: List[Dict[str, Any]] = []
    unmatched: List[Dict[str, Any]] = []

    try:
        # Group rows by village_code for fast indexed retrieval
        village_codes = list({str(r.get("village_code", "")).strip() for r in rows if r.get("village_code")})

        if not village_codes:
            # If no village_code provided in any row, all are unmatched
            return {"matched": [], "unmatched": [dict(r) for r in rows]}

        # Query candidate vouchers directly from report_invoice_classification (pre-joined & pre-calculated)
        placeholders = ", ".join(["%s"] * len(village_codes))
        query = f"""
        SELECT 
            id,
            financial_year,
            village_code,
            voucher_number,
            voucher_id,
            voucher_date,
            vendor_amount,
            vendor_name,
            activity_code,
            classification,
            confidence,
            file_url,
            voucher_details_url,
            asset_type,
            asset_category,
            asset_sub_category,
            focus_area,
            work_type,
            activity_name,
            activity_description,
            activity_type,
            activity_status,
            asset_unit_type,
            no_of_asset,
            physical_location_of_asset,
            is_handpump_maintenance,
            is_lighting_asset
        FROM report_invoice_classification
        WHERE village_code IN ({placeholders})
        """
        cursor.execute(query, village_codes)
        db_candidates = cursor.fetchall()

        # Build in-memory lookup index:
        # Composite Key: (village_code, voucher_number, voucher_date, vendor_amount, voucher_id) -> List of candidates
        lookup: Dict[tuple, List[Dict[str, Any]]] = {}
        for c in db_candidates:
            c_vc = str(c.get("village_code", "")).strip()
            c_vno = str(c.get("voucher_number", "")).strip()
            c_vdate = str(c.get("voucher_date", ""))
            c_amt = int(c.get("vendor_amount") or 0)
            c_vid = str(c.get("voucher_id") or "").strip()
            if not c_vid and c.get("voucher_details_url"):
                m = re.search(r'[?&]voucherID=([^&#]+)', str(c.get("voucher_details_url")), re.IGNORECASE)
                if m:
                    c_vid = m.group(1).strip()
            
            key = (c_vc, c_vno, c_vdate, c_amt, c_vid)
            lookup.setdefault(key, []).append(c)

        # Match each row
        for row in rows:
            in_vc = str(row.get("village_code", "")).strip()
            in_vno = str(row.get("voucher_number", "")).strip()
            in_vdate = _normalize_date(row.get("voucher_date"))
            in_amt = _normalize_amount(row.get("vendor_amount"))
            in_vid = _extract_voucher_id(row)
            in_vname = row.get("vendor_name", "")
            norm_in_vname = _normalize_text(in_vname)

            # Match ALL 5 search keys: village_code, voucher_number, voucher_date, vendor_amount, voucher_id
            lookup_key = (in_vc, in_vno, in_vdate, in_amt, in_vid)
            candidates = lookup.get(lookup_key, [])

            match_found = None

            if candidates:
                if norm_in_vname:
                    # Match specific vendor when vendor_name is provided
                    for c in candidates:
                        c_vname = _normalize_text(c.get("vendor_name", ""))
                        if norm_in_vname == c_vname or norm_in_vname in c_vname or c_vname in norm_in_vname:
                            match_found = c
                            break
                else:
                    match_found = candidates[0]

            if match_found:
                # Build enriched matched row preserving all original input keys
                res_item = dict(row)
                res_item["activity_code"] = match_found.get("activity_code") or ""
                # Activity financial year defaults to record FY or input FY
                res_item["activity_financial_year"] = match_found.get("financial_year") or row.get("financial_year") or ""
                res_item["classification"] = match_found.get("classification") or ""
                
                conf = match_found.get("confidence")
                res_item["confidence"] = f"{float(conf):.2f}" if conf is not None else ""
                
                res_item["file_url"] = match_found.get("file_url") or ""
                res_item["voucher_details_url"] = match_found.get("voucher_details_url") or ""

                # Direct columns from report table (no runtime calculations)
                res_item["asset_type"] = match_found.get("asset_type") or ""
                res_item["asset_category"] = match_found.get("asset_category") or ""
                res_item["asset_sub_category"] = match_found.get("asset_sub_category") or ""
                res_item["focus_area"] = match_found.get("focus_area") or ""
                res_item["work_type"] = match_found.get("work_type") or ""
                res_item["activity_name"] = match_found.get("activity_name") or ""
                res_item["activity_description"] = match_found.get("activity_description") or ""
                res_item["activity_type"] = match_found.get("activity_type") or ""
                res_item["activity_status"] = match_found.get("activity_status") or ""
                res_item["asset_unit_type"] = match_found.get("asset_unit_type") or ""

                raw_no_of_asset = match_found.get("no_of_asset")
                no_of_asset = ""
                if raw_no_of_asset is not None and str(raw_no_of_asset).strip() != "":
                    try:
                        f = float(raw_no_of_asset)
                        no_of_asset = int(f) if f.is_integer() else f
                    except (ValueError, TypeError):
                        no_of_asset = raw_no_of_asset
                res_item["no_of_asset"] = no_of_asset

                res_item["physical_location_of_asset"] = match_found.get("physical_location_of_asset") or ""
                res_item["is_handpump_maintenance"] = int(match_found.get("is_handpump_maintenance") or 0)
                res_item["is_lighting_asset"] = int(match_found.get("is_lighting_asset") or 0)

                matched.append(res_item)
            else:
                unmatched.append(dict(row))

    finally:
        cursor.close()
        conn.close()

    return {"matched": matched, "unmatched": unmatched}


# ---------------------------------------------------------------------
# API ROUTES
# ---------------------------------------------------------------------
@app.get("/health", tags=["Status"])
def health_check():
    """Health check endpoint: returns database connection, active URLs, and row count summary."""
    try:
        conn = _get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM report_invoice_classification")
        report_count = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM voucher_wise_summary_report")
        voucher_count = cursor.fetchone()[0]
        cursor.close()
        conn.close()

        cur_base_url = getattr(cfg, "API_BASE_URL", f"http://localhost:{getattr(cfg, 'API_PORT', 8000)}").rstrip("/")

        return {
            "status": "healthy",
            "database": cfg.DATABASE,
            "financial_year": cfg.FINANCIAL_YEAR,
            "base_url": cur_base_url,
            "match_endpoint": f"{cur_base_url}/api/match-vouchers",
            "swagger_docs": f"{cur_base_url}/docs",
            "report_invoice_classification_count": report_count,
            "voucher_wise_summary_report_count": voucher_count,
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database connection failed: {e}"
        )


@app.post("/api/match-vouchers", response_model=MatchResponse, tags=["Matching"])
@app.post("/match-vouchers", response_model=MatchResponse, tags=["Matching"], include_in_schema=False)
@app.post("/match", response_model=MatchResponse, tags=["Matching"], include_in_schema=False)
def match_vouchers_endpoint(payload: MatchRequest):
    """
    Match a batch of voucher rows against the report_invoice_classification table.
    
    Returns:
      - `matched`: rows found in database, enriched with activity_code, classification, confidence, etc.
      - `unmatched`: rows that could not be matched.
    """
    try:
        result = match_vouchers_batch(payload.rows)
        return result
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Matching failed: {e}"
        )


# ---------------------------------------------------------------------
# ENTRY POINT
# ---------------------------------------------------------------------
if __name__ == "__main__":
    host = getattr(cfg, "API_HOST", "0.0.0.0")
    port = getattr(cfg, "API_PORT", 8000)
    cur_base_url = getattr(cfg, "API_BASE_URL", f"http://localhost:{port}").rstrip("/")
    print("=" * 70)
    print("       EGRAMSWARAJ VOUCHER MATCHING API SERVER")
    print(f"       Listening Host: {host}:{port}")
    print(f"       Production URL: {cur_base_url}")
    print(f"       Database:       {cfg.DATABASE}")
    print(f"       Endpoint:       {cur_base_url}/api/match-vouchers")
    print(f"       Swagger Docs:   {cur_base_url}/docs")
    print("=" * 70)
    uvicorn.run("api_server:app", host=host, port=port, reload=False)

# 🚀 eGramSwaraj Voucher Matching & Enrichment API Documentation

Yeh documentation eGramSwaraj voucher matching API endpoint ke bare me complete guide hai. Yeh endpoint client se voucher rows leta hai aur `report_invoice_classification` table se match karke AI Image Classification (`Bill` / `Mustroll`), Activity Details aur Voucher URLs return karta hai.

---

## 📌 1. Endpoint Overview

| Property | Details |
| :--- | :--- |
| **URL** | `http://localhost:8000/api/match-vouchers` |
| **Alternative Aliases** | `/match-vouchers`, `/match` |
| **HTTP Method** | `POST` |
| **Content-Type** | `application/json` |
| **Interactive Swagger Docs** | [http://localhost:8000/docs](http://localhost:8000/docs) |
| **Target Database** | `master_config.DATABASE` (e.g. `egram_village_all_data_2026_27`) |
| **Target Table** | `report_invoice_classification` |

---

## 🔍 2. Matching Keys (Strict Composite Search)

Har incoming row ko database me in **5 primary keys ke exact match** se search kiya jaata hai:

1. **`village_code`**: Gram Panchayat / Village Code (e.g. `"42769"`).
2. **`voucher_date`**: Voucher Date (supported formats: `"2026-07-01 00:00:00"`, `"2026-07-01"`, `"01/07/2026"`).
3. **`voucher_number`**: Voucher Number (e.g. `"5THSFC/2026-27/P/11"`).
4. **`vendor_amount`**: Amount in Rupees (e.g. `"500"`, `"9,100"`, `9100`).
5. **`voucher_id`**: Portal Voucher ID (e.g. `"1196727"`).
6. **`vendor_name`** *(Vendor Disambiguation)*: Agar ek voucher me multiple vendor payments hain, toh exact vendor identify karta hai (e.g. `KAMLESH` vs `SUNDER PAL SINGH`).

> ⚠️ **IMPORTANT RULE**: 
> Search query me **ye 5 ki 5 keys ek saath match hona anivarya (mandatory) hai**. Agar `voucher_id` ya koi bhi doosri key mismatch hogi, toh record turant **`unmatched`** list me bhej diya jayega.

---

## 📥 3. Request Payload Format

Client ko `POST` request me `rows` array bhejna hota hai:

```json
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
    },
    {
      "sno": "103727134",
      "financial_year": "2026-2027",
      "village_code": "42769",
      "voucher_date": "2026-07-01 00:00:00",
      "voucher_number": "5THSFC/2026-27/P/13",
      "vendor_name": "JAGDISH",
      "vendor_amount": "7125",
      "voucher_id": "1196748"
    },
    {
      "sno": "103727135",
      "financial_year": "2026-2027",
      "village_code": "42769",
      "voucher_date": "2026-07-01 00:00:00",
      "voucher_number": "5THSFC/2026-27/P/13",
      "vendor_name": "MANSINGH",
      "vendor_amount": "9450",
      "voucher_id": "1196748"
    },
    {
      "sno": "103727136",
      "financial_year": "2026-2027",
      "village_code": "42769",
      "voucher_date": "2026-07-01 00:00:00",
      "voucher_number": "5THSFC/2026-27/P/13",
      "vendor_name": "KAMLESH",
      "vendor_amount": "9100",
      "voucher_id": "1196748"
    },
    {
      "sno": "103727137",
      "financial_year": "2026-2027",
      "village_code": "42769",
      "voucher_date": "2026-07-01 00:00:00",
      "voucher_number": "5THSFC/2026-27/P/13",
      "vendor_name": "SUNDER PAL SINGH",
      "vendor_amount": "9100",
      "voucher_id": "1196748"
    }
  ]
}
```

---

## 📤 4. Response Payload Format

Response me do lists aati hain:
1. **`matched`**: Jo rows DB me mil gayi, unme original fields ke saath-saath AI Image Classification, Voucher URLs, Activity Details aur Asset & Location Information add ho kar milti hain:
   - `activity_code`, `activity_financial_year`, `classification`, `confidence`, `file_url`, `voucher_details_url`
   - `asset_type`, `asset_category`, `asset_sub_category`, `focus_area`, `work_type`
   - `activity_name`, `activity_description`, `activity_type`, `activity_status`
   - `asset_unit_type`, `no_of_asset`, `physical_location_of_asset`
   - `is_handpump_maintenance`, `is_lighting_asset`
2. **`unmatched`**: Jo rows database me nahi mili (ya amount/vendor mismatch ho gaya).

```json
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
      "file_url": "https://egramswaraj.gov.in/FileRedirect.jsp?FD=Vouchers/PV/9&name=1784285742291~32947.jpeg",
      "voucher_details_url": "https://egramswaraj.gov.in/paymentVoucherDetail.do?finYear=2026-2027&PRIEntity_code=42769&stateCode=9&districtCode=109&blockCode=1386&villageCode=42769&voucherID=1196727",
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
      "no_of_asset": 2.0,
      "physical_location_of_asset": "Test Village D (601004)",
      "is_handpump_maintenance": 1,
      "is_lighting_asset": 0
    },
    {
      "sno": "103727134",
      "financial_year": "2026-2027",
      "village_code": "42769",
      "voucher_date": "2026-07-01 00:00:00",
      "voucher_number": "5THSFC/2026-27/P/13",
      "vendor_name": "JAGDISH",
      "vendor_amount": "7125",
      "voucher_id": "1196748",
      "activity_code": "126087573",
      "activity_financial_year": "2026-2027",
      "classification": "Mustroll",
      "confidence": "90.69",
      "file_url": "https://egramswaraj.gov.in/FileRedirect.jsp?FD=Vouchers/PV/9&name=1784286248180~33350.jpeg",
      "voucher_details_url": "https://egramswaraj.gov.in/paymentVoucherDetail.do?finYear=2026-2027&PRIEntity_code=42769&stateCode=9&districtCode=109&blockCode=1386&villageCode=42769&voucherID=1196748",
      "asset_type": "Movable",
      "asset_category": "Sanitation",
      "asset_sub_category": "Dustbin",
      "focus_area": "Sanitation",
      "work_type": "Fresh",
      "activity_name": "DUSTBIN PURCHASE AND INSTALLATION",
      "activity_description": "VILLAGE DUSTBIN INSTALLATION WORK",
      "activity_type": "Community Works",
      "activity_status": "COMPLETED",
      "asset_unit_type": "Number",
      "no_of_asset": 10.0,
      "physical_location_of_asset": "Main Market (124808)",
      "is_handpump_maintenance": 0,
      "is_lighting_asset": 0
    }
  ],
  "unmatched": [
    {
      "sno": "103727137",
      "financial_year": "2026-2027",
      "village_code": "42769",
      "voucher_date": "2026-07-01 00:00:00",
      "voucher_number": "5THSFC/2026-27/P/13",
      "vendor_name": "SUNDER PAL SINGH",
      "vendor_amount": "9100",
      "voucher_id": "1196748"
    }
  ]
}
```

---

## 📊 5. Field Descriptions (Response Enriched Fields)

### A. Core Classification & Voucher Details
| Field Name | Type | Description |
| :--- | :--- | :--- |
| `activity_code` | `string` | eGramSwaraj portal par is voucher ka Activity Code (e.g. `"126087573"`). |
| `activity_financial_year` | `string` | Activity ka Financial Year (e.g. `"2026-2027"`). |
| `classification` | `string` | AI EfficientNet Classifier dwara predict kiya gaya type: `"Bill"`, `"Mustroll"`, `"Other"`, ya `"Pending"`. |
| `confidence` | `string` | Classification confidence score percentage me (e.g. `"88.53"`). |
| `file_url` | `string` | Voucher ke uploaded bill/mustroll image ka direct download URL. |
| `voucher_details_url` | `string` | eGram portal ka payment voucher detail page URL (`paymentVoucherDetail.do?...`). |

### B. Activity & Asset Information (Pre-Calculated in Report)
| Field Name | Type | Description |
| :--- | :--- | :--- |
| `asset_type` | `string` | Asset ka Type (e.g. `"Immovable"`, `"Movable"`). |
| `asset_category` | `string` | Asset ki Category (e.g. `"Water Sources & Structures"`, `"Electrification"`). |
| `asset_sub_category` | `string` | Asset Sub-Category (e.g. `"Hand pump"`, `"Solar street light"`). |
| `focus_area` | `string` | GP Plan ka Focus Area (e.g. `"Drinking Water"`, `"Rural Electrification"`). |
| `work_type` | `string` | Work ka Nature (e.g. `"Maintenance"`, `"Fresh"`, `"Upgradation"`). |
| `activity_name` | `string` | Activity ka poora naam (e.g. `"HANDPUMP MARAMMAT KARYA"`). |
| `activity_description` | `string` | Activity ka description text. |
| `activity_type` | `string` | Activity Type (e.g. `"Community Works"`, `"Individual Beneficiary"`). |
| `activity_status` | `string` | Current Activity Status (e.g. `"WORK ONGOING"`, `"COMPLETED"`). |
| `asset_unit_type` | `string` | Unit ka measurement type (e.g. `"Number"`, `"Kilometer"`, `"Meter"`). |
| `no_of_asset` | `float / null` | Activity me assets ki sankhya (e.g. `2.0`, `350.0`). |
| `physical_location_of_asset` | `string` | Portal par darj physical location / village with census code (e.g. `"Bhilawati (124808)"`). |
| `is_handpump_maintenance` | `int (0/1)` | **1** agar `asset_sub_category` me Hand pump ho AND `work_type` me Maintenance ho; anyatha **0**. Report banate waqt pre-calculated. |
| `is_lighting_asset` | `int (0/1)` | **1** agar lighting asset ho; anyatha **0** (Report banate waqt pre-calculated). |

---

## 🛠️ 6. API Server Start Kaise Karein

Server chalane ke do options hain:

### Option A: Direct API script run karein
```bash
python api_server.py
```

### Option B: Master runner ke through run karein
```bash
python run_master.py --api
```

Server start hone par output:
```text
Starting eGramSwaraj API Server on http://0.0.0.0:8000
Database: egram_village_all_data_2026_27
Docs available at: http://localhost:8000/docs
```

---

## 🩺 7. Health Check Endpoint

Database connection aur table row counts verify karne ke liye health endpoint:

* **URL**: `http://localhost:8000/health`
* **Method**: `GET`
* **Sample Response**:
```json
{
  "status": "healthy",
  "database": "egram_village_all_data_2026_27",
  "financial_year": "2026",
  "report_invoice_classification_count": 1420,
  "voucher_wise_summary_report_count": 1420,
  "timestamp": "2026-09-03T12:33:09.178809"
}
```

---

## 💻 8. Code Examples (Calling the API)

### Python (`requests` library)
```python
import requests

url = "http://localhost:8000/api/match-vouchers"
payload = {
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

response = requests.post(url, json=payload)
data = response.json()

print(f"Matched count: {len(data['matched'])}")
print(f"Unmatched count: {len(data['unmatched'])}")
```

### cURL
```bash
curl -X POST "http://localhost:8000/api/match-vouchers" \
     -H "Content-Type: application/json" \
     -d '{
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
     }'
```

### JavaScript / Node.js (`fetch`)
```javascript
const response = await fetch("http://localhost:8000/api/match-vouchers", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({
    rows: [
      {
        sno: "103727133",
        financial_year: "2026-2027",
        village_code: "42769",
        voucher_date: "2026-07-01 00:00:00",
        voucher_number: "5THSFC/2026-27/P/11",
        vendor_name: "rup kishor #47lakhan lal vard no 13",
        vendor_amount: "500",
        voucher_id: "1196727"
      }
    ]
  })
});

const result = await response.json();
console.log("Matched:", result.matched);
console.log("Unmatched:", result.unmatched);
```

---

## ⚙️ 9. Configuration (`master_config.py`)

Aap API server aur **Production / Live URL** ki settings [master_config.py](file:///c:/Users/manuo/OneDrive/Desktop/EgramSwaraj%20Project/Automation_EgramSwaraj/master_config.py) me customize kar sakte hain:

```python
# =====================================================================
# API SERVER & PRODUCTION URL SETTINGS (api_server.py)
# =====================================================================
API_HOST = os.getenv("API_HOST", "0.0.0.0")
API_PORT = int(os.getenv("API_PORT", 8000))

# Production / Public Base URL:
# Jab live server par deploy karein, toh yahan apna live domain ya server IP daalein:
# Example: "https://api.yourdomain.com" ya "http://192.168.1.50:8000"
API_BASE_URL = os.getenv("API_BASE_URL", f"http://localhost:{API_PORT}").rstrip("/")

# CORS Allowed Origins:
API_CORS_ORIGINS = ["*"]
```

### 🌐 Live / Production Par Localhost Kaise Hatayein:
1. **Config file ke zariye**:
   [master_config.py](file:///c:/Users/manuo/OneDrive/Desktop/EgramSwaraj%20Project/Automation_EgramSwaraj/master_config.py) me `API_BASE_URL` ko apne live domain se replace karein:
   ```python
   API_BASE_URL = "https://api.egramswaraj.yourdomain.com"
   ```
2. **Environment Variable ke zariye (No code change)**:
   Server / Docker / Cloud environment me variable set karein:
   ```bash
   # Windows PowerShell
   $env:API_BASE_URL="https://api.egramswaraj.yourdomain.com"

   # Linux / Bash
   export API_BASE_URL="https://api.egramswaraj.yourdomain.com"
   ```
> Jab aap `API_BASE_URL` set karenge, toh Swagger UI (`/docs`), Health Check (`/health`), aur Endpoint URLs automatically aapke live production domain par shift ho jayenge!


import os

DB_CONFIG = {
'host': 'localhost', 
'user': 'root', 'password': '', 
'database': 'egram_all_data_2026_27',
'port': 3306
}

SOURCE_TABLE = "image_classification_results"
VOUCHER_TABLE = "voucher_wise_summary_report"
DESTINATION_TABLE = "structured_data_results"
ITEMS_DESTINATION_TABLE = "structured_data_items"

CLASSIFICATION_FILTER = ['Bill']
DISTRICT = "prayagraj"
MONTH = None

FIELDS_TO_EXTRACT = [
    "vendor_name", "payee_name", "invoice_number", "invoice_date", "gstin",
    "phone_number", "bank_name", "bank_account_number", "ifsc_code",
    "subtotal", "cgst", "sgst", "igst", "gst_amount", "tds", "grand_total", "items"
]

FIELD_DESCRIPTIONS = {
    "vendor_name":         "Company/shop name at top of bill (e.g. PRIYA ENTERPRISES, Mishra Building Supplier)",
    "invoice_number":      "Invoice/bill/serial number (e.g. 08, 135, 2769)",
    "invoice_date":        "Date of invoice (format DD.MM.YY or DD/MM/YYYY)",
    "gstin":               "15-character GST number (e.g. 09BHAPY5301A1Z0)",
    "phone_number":        "Phone / Mobile number of vendor/payee",
    "bank_name":           "Bank name from bank details section",
    "bank_account_number": "Bank account number (9-18 digits)",
    "ifsc_code":           "IFSC code (e.g. BARB0JANGHA)",
    "subtotal":            "Amount before tax / Total Amount Before Tax",
    "cgst":                "CGST tax amount",
    "sgst":                "SGST tax amount",
    "igst":                "IGST tax amount",
    "gst_amount":          "Total GST / tax amount",
    "tds":                 "TDS (Tax Deducted at Source) amount deducted from the payment",
    "grand_total":         "Final payable / Total Amount After Tax / Grand Total",
    "items":               "List of goods with name, quantity, rate, amount",
}

CSV_DIR = os.path.dirname(os.path.abspath(__file__))
EXPORT_CSV_FILE = os.path.join(CSV_DIR, "pending_images.csv")

MANUAL_STRUCTURED_RESULTS_CSV = "C:/Users/manuo/OneDrive/Desktop/EgramSwaraj Project/Model_Extrection_data/batch_results/structured_results_gemini_pending_images_prayag.csv"
MANUAL_STRUCTURED_RESULTS_ITEMS_CSV = "C:/Users/manuo/OneDrive/Desktop/EgramSwaraj Project/Model_Extrection_data/batch_results/structured_results_items_gemini_pending_images_prayag.csv"

if MONTH and DISTRICT:
    dist = DISTRICT[0] if isinstance(DISTRICT, list) else DISTRICT
    month_cap = str(MONTH).strip().capitalize()
    dist_cap = str(dist).strip().capitalize()
    month_low = str(MONTH).strip().lower()
    dist_low = str(dist).strip().lower()
    
    STRUCTURED_RESULTS_CSV = os.path.join(CSV_DIR, month_cap, dist_cap, f"structured_results_{month_low}_{dist_low}.csv")
    STRUCTURED_RESULTS_ITEMS_CSV = os.path.join(CSV_DIR, month_cap, dist_cap, f"structured_results_items_{month_low}_{dist_low}.csv")
else:
    STRUCTURED_RESULTS_CSV = os.path.join(CSV_DIR, "structured_results.csv")
    STRUCTURED_RESULTS_ITEMS_CSV = os.path.join(CSV_DIR, "structured_results_items.csv")

# Load Gemini API keys from environment or .env (never commit real keys)
def _load_gemini_api_keys():
    env_val = os.getenv("GEMINI_API_KEYS", "").strip()
    if not env_val:
        for env_path in (
            os.path.join(CSV_DIR, ".env"),
            os.path.join(os.path.dirname(CSV_DIR), ".env"),
        ):
            if os.path.exists(env_path):
                with open(env_path, "r", encoding="utf-8") as f:
                    for line in f:
                        s = line.strip()
                        if s.startswith("GEMINI_API_KEYS="):
                            env_val = s.split("=", 1)[1].strip().strip('"\'')
                            break
            if env_val:
                break
    return [k.strip() for k in env_val.split(",") if k.strip()]

GEMINI_API_KEYS = _load_gemini_api_keys()


DB_CONFIG = {
'host': 'localhost', 
'user': 'root', 
'password': '', 
'database': 'egram_all_data_2026_27',  
'port': 3306
}

EXPORT_FORMAT = 'excel'

TARGET_TABLE = [
'approved_action_plan_report', 
'voucher_wise_summary_report', 
'voucher_wise_summary_report_payment', 
# 'm_actionsoft_photo_uploaded_report', 
# 'view_activity_details_activity_details',
# 'view_activity_details_fund_allocation', 
# 'view_activity_details_technical_approval_details',
# 'view_activity_details_administrative_approval_details',
# 'view_activity_details_physical_progress_details', 
# 'view_activity_details_expenditure_details', 
'image_classification_results', 
# 'structured_data_results',
# 'structured_data_items'
]
DISTRICT_FILTER = None
MONTH_FILTER = None
START_DATE = None
END_DATE = None
OUTPUT_DIR = 'data'
EXCEL_MAX_ROWS_PER_SHEET = 1000000
FETCH_CHUNK_SIZE = 100000

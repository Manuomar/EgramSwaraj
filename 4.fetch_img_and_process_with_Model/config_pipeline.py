
import os

IMAGES_TO_PROCESS = None
DOWNLOAD_TIMEOUT = 30
DOWNLOAD_RETRIES = 3
MAX_IMAGE_SIZE = 5 * 1024 * 1024
DOWNLOAD_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "downloaded_images")
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

MODEL_PATH = "best_model.pth"
LABEL_MAP_PATH = "label_map.json"
MODEL_NAME = "efficientnet_b2"
IMG_SIZE = 260
BATCH_SIZE = 16
BATCH_TIMEOUT = 0.1
DROPOUT = 0.3

CONFIDENCE_THRESHOLD = 60
ENABLE_TTA = True
TTA_VIEWS = 5
USE_CENTER_CROP = True
CONFIDENCE_MARGIN = 15.0
OTHER_OVERRIDE_THRESHOLD = 20.0

DEVICE = None
DB_CONFIG = {
    'host': 'localhost',
    'user': 'root',
    'password': '', 
    'database': 'test_egram', 
    'port': 3306
}
DATABASE = 'test_egram'
SOURCE_TABLE = "voucher_wise_summary_report"
RESULTS_TABLE = "image_classification_results"

DISTRICT = None
EXCEPT_DISTRICT = None
MONTH = None 
RESET_MONTH = None
RESET_STATUS_CODES = None
DB_FETCH_BATCH_SIZE = 400
BASE_WHERE_CLAUSE = "file_url IS NOT NULL AND file_url != ''"

SAVE_CSV = False
CSV_FILE = "classification_results_month_wise.csv"

USE_THREADING = True
MAX_WORKERS = 40

# ⚡ eGramSwaraj Automation — All Run Commands Cheat Sheet (`run.md`)

Is document me project ke sabhi **Execution Commands** category-wise diye gaye hain, jise aap direct copy-paste karke terminal me chala sakte hain.

---

## 📑 Quick Navigation
1. [Master Orchestrator Commands (`run_master.py`)](#1-master-orchestrator-commands-run_masterpy)
2. [API Server Commands (`api_server.py`)](#2-api-server-commands-api_serverpy)
3. [Component-wise Individual Commands](#3-component-wise-individual-commands)
4. [Database & Status Commands](#4-database--status-commands)
5. [Production & Daily Workflow Recipes](#5-production--daily-workflow-recipes)

---

## 1. Master Orchestrator Commands (`run_master.py`)

Ye commands pure automation pipeline ko control karte hain:

| Command | Kya Karta Hai (Description) |
| :--- | :--- |
| `python run_master.py` | **Full Pipeline Run**: Auto-Loop enabled hone par complete hote hi automatically approved_action reset karke dobara run hoga |
| `python run_master.py --loop` | **Force Continuous Loop**: Chahe config me loop False ho, ye zabardasti continuous auto-restart loop me chalega |
| `python run_master.py --no-loop` | **Single Run (No Loop)**: Sirf ek baar run karega aur loop nahi karega |
| `python run_master.py --loop-delay 15` | **Custom Delay Loop**: Agla cycle start hone se pehle 15 seconds ka wait karega |
| `python run_master.py --reset-approved` | **Reset Only**: `approved_action_plan_report` ke flags (`get_voucher_details=0`, `get_photo_uploaded=0`) turant reset karke exit hoga |
| `python run_master.py --api` | **API Server Start**: Voucher Matching FastAPI Server start karta hai (Port 8000 par) |
| `python run_master.py --scraper-only` | **Sirf Scraper**: Sirf data scrape karega (Classification & Export skip) |
| `python run_master.py --classifier-only` | **Sirf AI Classifier**: Jo images abhi tak classify nahi hui hain, unhe classify karega |
| `python run_master.py --report-only` | **Sirf Report Sync**: Source data se `report_invoice_classification` table generate karega |
| `python run_master.py --export` | **Instant Excel Export**: Sabhi tables ka formatted Excel export banayega `data/` folder me |
| `python run_master.py --format` | **Excel Formatting**: Data export hone ke baad multi-sheet styling format karega |
| `python run_master.py --status` | **Summary Report**: Action plan, date tracking aur database status terminal par dikhayega |
| `python run_master.py --sync-status` | **Download Tracker Report**: Kab download hua, kis date range ka hua aur kitna data aaya dikhayega |
| `python run_master.py --init-db` | **Database Setup**: Active database me sabhi zaroori tables create/verify karega |
| `python run_master.py --migrate` | **Date Migration**: `approved_action_plan_report` me tracking columns add karega |

---

## 2. API Server Commands (`api_server.py`)

Voucher Matching API jisme client se payload aayega aur matching karke Bill/Mustroll classification return karega:

### Server Start:
```bash
# Option A: Direct script run
python api_server.py

# Option B: Master runner ke through run
python run_master.py --api
```

python 3.6.9
``` 
.\venv369\python.exe run_master.py
```

### URLs:
* **Interactive Swagger UI**: `http://localhost:8000/docs` (ya aapke `API_BASE_URL/docs` par)
* **Voucher Match Endpoint**: `POST http://localhost:8000/api/match-vouchers`
* **Health Check**: `GET http://localhost:8000/health`

> 🌐 **Production URL Setting**:
> Live server par localhost hatane ke liye `master_config.py` me `API_BASE_URL = "https://api.yourdomain.com"` set karein ya environment variable `$env:API_BASE_URL="https://api.yourdomain.com"` set karein.

### Quick Health Test Command:
```bash
curl http://localhost:8000/health
```

---

## 3. Component-wise Individual Commands

Agar aapko kisi specific component ko akele run ya debug karna ho:

### A. Scraper Modules (`egram_scraper/`):
```bash
# 1. Action Plan & Villages hierarchy fetch karne ke liye (Step 1)
python egram_scraper/Approved_Action_Plan_Report.py

# 2. Vouchers fetch karne ke liye (Step 2 - Multithreaded fast scraper)
python egram_scraper/Voucher_Wise_Summary_Report_fast.py

# 3. Activity details fetch karne ke liye
python egram_scraper/View_Activity_Details_Report_fast.py

# 4. ActionSoft uploaded photos fetch karne ke liye
python egram_scraper/M_ActionSoft_Photo_Uploaded_Report.py

# 5. Expenditure details fetch karne ke liye
python egram_scraper/Expenditure_Details_Report.py
```

### B. Image Classifier Module (`image_classifier/`):
```bash
# Unclassified vouchers ki images download karke EfficientNet AI model se classify karega
python image_classifier/run_pipeline.py
```

### C. Data Export Modules (`data_export/`):
```bash
# 1. Database se all tables Excel me export karega
python data_export/export_data.py

# 2. Exported Excel file ko format & style karega
python data_export/format_multi_sheet_in_input.py
```

---

## 4. Database & Status Commands

Database status dekhne aur tables verify karne ke liye:

### Status check karein:
```bash
python run_master.py --status
```

### Download Tracker (Sync Status) check karein:
```bash
python run_master.py --sync-status
```

### Active Database & Tables list verify karein:
```bash
python -c "import mysql.connector, master_config as cfg; conn = mysql.connector.connect(**cfg.DB_CONFIG); cur = conn.cursor(); cur.execute('SHOW TABLES'); print('Current DB:', cfg.DATABASE); print('Tables:', [r[0] for r in cur.fetchall()]); conn.close()"
```

### Sub-project configs regenerate karein (master_config se sync):
```bash
python -c "import run_master; run_master.generate_all_configs(); print('All configs synchronized!')"
```

---

## 5. Production & Daily Workflow Recipes

### Recipe 1: "Roz ka daily run (Fastest)"
Roz subah naye vouchers fetch aur classify karne ke liye:
```bash
# 1. Config check: master_config.py me SKIP_STEP1_IF_VILLAGES_EXIST = True rakhein
# 2. Run master pipeline:
python run_master.py
```
> *Ye step 1 skip karega, sirf naye vouchers download karega aur unhe classify karke report update kar dega.*

---

### Recipe 2: "Sirf voucher classify karne hain (No scraping)"
Agar vouchers pehle se downloaded hain aur sirf classifier chalana hai:
```bash
python run_master.py --classifier-only
python run_master.py --report-only
```

---

### Recipe 3: "Month-End Excel file chahiye"
Kisi bhi samay updated Excel export nikalne ke liye:
```bash
python run_master.py --export
```
> *Output file `data/` folder me `All_Tables_Export_All_Districts_<timestamp>.xlsx` ke naam se save hogi.*

---

### Recipe 4: "API Server 24x7 background me chalana"
Production me API server ko background process ya service ke roop me chalane ke liye:
```bash
# Background me run karein (Windows PowerShell):
Start-Process python -ArgumentList "api_server.py" -NoNewWindow
```

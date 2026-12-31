"""
Zilla Panchayat voucher report builder (v3 format) - FAST version for large files (10-15 lakh+ rows).


tables required "voucher_wise_summary_report", "voucher_wise_summary_report_payment", "view_activity_details_expenditure_details" in zilla_panchayat database



Key differences vs the openpyxl version:
- Reads with python-calamine (Rust-based) instead of openpyxl -> ~7-10x faster reads,
  much lower memory overhead per cell.
- Writes with xlsxwriter in constant_memory mode (streams rows to disk, doesn't hold the
  whole output workbook in RAM).
- Single pass over the main voucher table while writing output rows directly (no giant
  intermediate `out_rows` list held in memory).

Logic (unchanged from the correctness fixes already validated on the April-Aug file):
- Multiple pay/transaction rows for the same voucher -> merged into ONE output row with
  Vendor Name / Transaction Mode / Transaction Amount / Cheque No / Cheque Date joined by " | ".
- Activity Code is identical for every activity row of a given voucher -> printed once.
- Status is genuinely per real transaction line (verified via each row's unique `sno` in the
  source) -> every activity row's status is kept, joined by " | ", no de-duplication.
"""

import re
import time
import datetime
from collections import defaultdict
from python_calamine import CalamineWorkbook
import xlsxwriter

SRC = "/mnt/user-data/uploads/Zilla_panchayat_april_to_aug.xlsx"
OUT = "/mnt/user-data/outputs/Zilla_Panchayat_Voucher_Transactions_AprToAug.xlsx"

t_start = time.time()

print("Loading workbook with calamine...")
wb = CalamineWorkbook.from_path(SRC)

# ---------- 1. Pay / transaction-level table ----------
t0 = time.time()
pay_sheet = wb.get_sheet_by_name('voucher_wise_summary_report_pay').to_python()
print(f"pay rows: {len(pay_sheet)-1}  ({time.time()-t0:.1f}s)")

cheque_no_re = re.compile(r'Cheque No\s*:\s*([^|]+)')
cheque_date_re = re.compile(r'Cheque Date\s*:\s*([^|]+)')

pay_by_voucher = defaultdict(list)
# cols: 0 sno,1 vwsr_sno,2 mode,3 details,4 name,5 amount
for r in pay_sheet[1:]:
    vwsr_sno, mode, details, name, amount = r[1], r[2], r[3] or '', r[4], r[5]
    m_no = cheque_no_re.search(details)
    m_dt = cheque_date_re.search(details)
    pay_by_voucher[vwsr_sno].append((
        mode or '',
        name or '',
        amount,
        m_no.group(1).strip() if m_no else '',
        m_dt.group(1).strip() if m_dt else '',
    ))
del pay_sheet

# ---------- 2. Activity table (activity_code + status), keyed by (voucher_no, district) ----------
t0 = time.time()
act_sheet = wb.get_sheet_by_name('view_activity_details_expenditu').to_python()
print(f"activity rows: {len(act_sheet)-1}  ({time.time()-t0:.1f}s)")

act_by_key = defaultdict(list)
# cols: 0 sno,1 village_code,2 plan_code,3 activity_code,4 scheme_name,5 component_name,
# 6 voucher_no,7 expenditure_amount,8 voucher_type,9 payment_done_by(district),10 status,11 district_code
for r in act_sheet[1:]:
    voucher_no, activity_code, district, status = r[6], r[3], r[9], r[10]
    if voucher_no:
        act_by_key[(voucher_no, district)].append((activity_code, status))
del act_sheet

# ---------- 3. Main voucher-level table + write output in one streaming pass ----------
t0 = time.time()
main_sheet = wb.get_sheet_by_name('voucher_wise_summary_report').to_python()
print(f"main rows: {len(main_sheet)-1}  ({time.time()-t0:.1f}s)")

HEADER = ['Voucher SNo','Financial Year','Month','District','District Code','Scheme Name',
          'Voucher Date','Voucher No','Account Head','Voucher Amount (Rs)','Particulars',
          'Vendor Name','Transaction Mode','Transaction Amount (Rs)','Cheque No','Cheque Date',
          'Activity Code','Status','Voucher Details URL']

wbo = xlsxwriter.Workbook(OUT, {'constant_memory': True, 'default_date_format': 'dd/mm/yyyy'})
ws_out = wbo.add_worksheet('Voucher Transactions')

header_fmt = wbo.add_format({'bold': True, 'bg_color': '#4472C4', 'font_color': 'white', 'border': 1})
date_fmt = wbo.add_format({'num_format': 'dd/mm/yyyy'})

for c, h in enumerate(HEADER):
    ws_out.write(0, c, h, header_fmt)

widths = [10,12,10,16,12,30,12,20,45,16,30,30,20,18,14,14,14,10,55]
for c, w in enumerate(widths):
    ws_out.set_column(c, c, w)
ws_out.freeze_panes(1, 0)

multi_count = 0
no_txn_count = 0
no_act_count = 0

out_row_idx = 1
t0 = time.time()
# cols: 0 sno,1 fy,2 month,3 district,4 block,5 village,6 village_code,7 type,8 act_code,
# 9 act_name,10 scheme_name,11 voucher_date,12 voucher_no,13 account_head,14 amount_in_rs,
# 15 particulars,16 file_url,17 voucher_details_url,18,19,20 district_code,21 image_classified
for r in main_sheet[1:]:
    sno = int(r[0]) if r[0] != '' else r[0]
    fy, month, district = r[1], r[2], r[3]
    scheme_name = r[10]
    voucher_date = r[11]
    voucher_no = r[12]
    account_head = r[13]
    amount_in_rs = r[14]
    particulars = r[15]
    voucher_details_url = r[17]
    district_code = r[20]
    if isinstance(district_code, float) and district_code.is_integer():
        district_code = int(district_code)

    txns = pay_by_voucher.get(sno, [])
    if not txns:
        no_txn_count += 1
        vendor = mode = txn_amt = cheque_no = cheque_date = ''
    else:
        if len(txns) > 1:
            multi_count += 1
        vendor = ' | '.join(t[1] for t in txns)
        mode = ' | '.join(t[0] for t in txns)
        txn_amt = ' | '.join(str(t[2]) for t in txns)
        cheque_no = ' | '.join(t[3] for t in txns if t[3]) or ''
        cheque_date = ' | '.join(t[4] for t in txns if t[4]) or ''

    acts = act_by_key.get((voucher_no, district), [])
    if not acts:
        no_act_count += 1
        activity_code = ''
        status = ''
    else:
        raw_code = acts[0][0]
        if raw_code in (None, ''):
            activity_code = ''
        elif isinstance(raw_code, float) and raw_code.is_integer():
            activity_code = str(int(raw_code))
        else:
            activity_code = str(raw_code)
        status = ' | '.join((a[1] or '') for a in acts)

    row = [sno, fy, month, district, district_code, scheme_name, voucher_date, voucher_no,
           account_head, amount_in_rs, particulars, vendor, mode, txn_amt, cheque_no, cheque_date,
           activity_code, status, voucher_details_url]

    for c, val in enumerate(row):
        if isinstance(val, (datetime.date, datetime.datetime)):
            ws_out.write_datetime(out_row_idx, c, val, date_fmt)
        elif val is None or val == '':
            ws_out.write_blank(out_row_idx, c, None)
        else:
            ws_out.write(out_row_idx, c, val)
    out_row_idx += 1

print(f"processed + wrote {out_row_idx-1} rows in {time.time()-t0:.1f}s")
print("multi-transaction vouchers:", multi_count, " no pay row:", no_txn_count, " no activity data:", no_act_count)

wbo.close()
print(f"Saved: {OUT}")
print(f"TOTAL TIME: {time.time()-t_start:.1f}s")
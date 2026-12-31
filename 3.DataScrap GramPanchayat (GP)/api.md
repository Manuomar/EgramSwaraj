# eGramSwaraj API Documentation — Gram Panchayat (Village) Module

Yeh document **Gram Panchayat Level** (Village Module) mein use hone wali sabhi eGramSwaraj Government APIs, unke endpoints, HTTP methods, request payloads, response data aur Database mapping ki detail deta hai.

---

## Overview of APIs Used

| Step | Feature / Report | HTTP Method | Endpoint URL | Level / Entity |
|------|-----------------|-------------|--------------|----------------|
| **Step 1** | Approved Action Plan Report | `POST` | `https://egramswaraj.gov.in/approveActionPlanData.do` | State ➔ District ➔ Block ➔ Gram Panchayat |
| **Step 2** | M-ActionSoft Photo Uploaded | `POST` | `https://egramswaraj.gov.in/photoUploadedPlanYearWise.do` | `lbType="3"`, `gpCode=village_code` |
| **Step 3A** | Voucher Listing by Month | `GET` | `https://egramswaraj.gov.in/voucherWiseReport.do` | `state`, `district`, `block`, `village` |
| **Step 3B** | Single Voucher Payment Detail | `GET` | `https://egramswaraj.gov.in/<voucher_url>` | Single Voucher Detail |
| **Step 4** | View Activity Details (5 Tables) | `POST` | `https://egramswaraj.gov.in/getViewActivityDetailsReport.do` | `workType="1"`, `activityCd` |
| **Step 5** | Expenditure Details Report | `POST` | `https://egramswaraj.gov.in/getViewActivityDetailsReport.do` | `workType="1"`, `activityCd` |

---

## Detailed API Specifications

### 1. Step 1: Approved Action Plan Report (Villages List)

- **URL:** `https://egramswaraj.gov.in/approveActionPlanData.do`
- **Method:** `POST`
- **Request Headers:** `Content-Type: application/x-www-form-urlencoded`
- **Payload:**
  ```json
  {
    "state_code": "9",
    "plan_year": "2026",
    "status_Level": "2",
    "accordionflg": "2"
  }
  ```
- **Drill-down API (JavaScript Call):**
  `getgpreport(state_code, status_code, year, district_code, block_code, local_body_typ_cd)`
- **Response Format:** HTML Table (`#statewise-report`)
- **Extracted Fields:** `district`, `district_code`, `block`, `block_code`, `village`, `village_code`, `plan_year`
- **Target MySQL Table:** `approved_action_plan_report`

---

### 2. Step 2: M-ActionSoft Photo Uploaded Report

- **URL:** `https://egramswaraj.gov.in/photoUploadedPlanYearWise.do`
- **Method:** `POST`
- **Request Headers:** `Content-Type: application/x-www-form-urlencoded`
- **Payload:**
  ```json
  {
    "fyear": "2026",
    "lbType": "3",
    "gpCode": "<village_code>"
  }
  ```
- **Response Format:** HTML Table (`table.table-striped`)
- **Extracted Fields:**
  - `activity_code` (regex from `(Activity ID)` text)
  - `activity_name`
  - `activity_status`
  - `asset_name`
  - `asset_stage`
  - `latitude`, `longitude`
  - `status`, `image_url`
  - `uploaded_date`
- **Target MySQL Table:** `m_actionsoft_photo_uploaded_report`
- **UNIQUE Key:** `uq_photo (village_code, activity_code, image_url, uploaded_date)`

---

### 3. Step 3: Voucher-Wise Summary Report

#### 3A. Voucher Listing API
- **URL:** `https://egramswaraj.gov.in/voucherWiseReport.do`
- **Method:** `GET`
- **Query Parameters:**
  ```text
  voucherWise=Y
  finYear=2026-2027
  month=4
  schemewise=P
  state=9
  district=<district_code>
  block=<block_code>
  village=<village_code>
  schemeCode=-1
  ```
- **Response Format:** HTML Table (`table tbody tr`)
- **Extracted Fields:** Array of single voucher URL hrefs (`viewVoucherDetail...`)

#### 3B. Single Voucher Detail API
- **URL:** `https://egramswaraj.gov.in/<href_url>`
- **Method:** `GET`
- **Response Format:** HTML (Lists `ul.row_listing`, `table.formtable`, `tr[data-ng-repeat]`)
- **Extracted Fields:**
  - Voucher metadata: `Voucher No`, `Voucher Date`, `Financial Year`, `Month`, `Scheme Name`, `Account Head`, `Amount (in Rs.)`, `Particulars`
  - Payment details array: `mode`, `details`, `name`, `amount`
  - Attached PDF URL: `real_file_url` (`FileRedirect.jsp...`)
- **Target MySQL Tables:** `voucher_wise_summary_report`, `voucher_wise_summary_report_payment`
- **UNIQUE Key:** `uq_voucher_url (voucher_details_url)`

---

### 4. Step 4: View Activity Details Report (5 Tables)

- **URL:** `https://egramswaraj.gov.in/getViewActivityDetailsReport.do`
- **Method:** `POST`
- **Payload:**
  ```json
  {
    "workType": "1",
    "activityCd": "<activity_code>",
    "assetCd": "",
    "captchaAnswer": ""
  }
  ```
- **Response Format:** HTML Cards with Tables (`div.card`, `table`)
- **Extracted Tables (5 Sections):**
  1. `Activity Details` ➔ `view_activity_details_activity_details`
  2. `Fund Allocation` ➔ `view_activity_details_fund_allocation`
  3. `Technical Approval Details` ➔ `view_activity_details_technical_approval_details`
  4. `Administrative Approval Details` ➔ `view_activity_details_administrative_approval_details`
  5. `Physical Progress Details` ➔ `view_activity_details_physical_progress_details`
- **UNIQUE Keys:** All 5 child tables have composite unique keys + `INSERT IGNORE`.

---

### 5. Step 5: Expenditure Details Report

- **URL:** `https://egramswaraj.gov.in/getViewActivityDetailsReport.do`
- **Method:** `POST`
- **Payload:**
  ```json
  {
    "workType": "1",
    "activityCd": "<activity_code>",
    "assetCd": "",
    "captchaAnswer": ""
  }
  ```
- **Response Format:** HTML Section (`Expenditure Details` card table)
- **Extracted Fields:** `scheme_name`, `component_name`, `voucher_no`, `expenditure_amount`, `voucher_type`, `payment_done_by`, `status`
- **Target MySQL Table:** `view_activity_details_expenditure_details`
- **UNIQUE Key:** `uq_expenditure (activity_code, voucher_no, expenditure_amount)`

# KariyaHesab Integration for ERPNext 16

A native extension of the ERPNext **Accounting** module that synchronizes ERPNext
**Sales Invoices** with the **Kisan / mizeOnline** Modian invoice API (spec v7.7.1),
registering them in Iran's tax system (سامانه مودیان) through the trusted-company
terminal.

See [`../KISAN_API.md`](../KISAN_API.md) for the API reference (auth, endpoints,
fields, code lists) and [`../ERPNEXT_INTEGRATION_PLAN.md`](../ERPNEXT_INTEGRATION_PLAN.md)
for the design. A Persian user/admin guide ships in
[`docs/راهنمای_ماژول_کاریاحساب.docx`](docs/).

## Authentication

Configure **KariyaHesab Settings** with your **username + password** (and optional economic
code). The connector logs in to `/identity/api/ServiceToken`, caches the **10-minute bearer
token**, and reuses it across workers. Use the **Test Connection** button to verify
credentials, and **Run Sync Now** to sweep eligible invoices.

## Features

- **Per-invoice sync status** (`Not Sent`, `Queued`, `Sending`, `Sent Successfully`,
  `Failed`, `Retrying`, `Voided`) shown as a colored indicator on the invoice and list view.
- **Manual "Send to KariyaHesab"** + **Preview / Validate** (dry-run payload + accounting
  controls) buttons on each Sales Invoice.
- **Commodity registration** — the API's hard prerequisite: per-Item button and a bulk
  **Register All Items** action in Settings.
- **Payment registration** for credit / cash+credit invoices (InvoicePaymentTerminal).
- **Buyer identity inquiry** button on Customer.
- **Modian status polling** (Karpoosheh state, list 7) after send and hourly for
  in-flight invoices.
- **Scheduled sync** (default daily 00:00, configurable cron) that batches eligible invoices.
- **Sent**, **Unsent / Failed** and **Reconciliation** reports with bulk send actions.
- **Automatic retry** (exponential backoff, transient errors only) and **parallel
  processing** with configurable concurrency.
- **Full audit log** of every attempt (request, response, timing, retries, trigger).

## Operations mapped

| ERPNext event                        | Operation             | Endpoint                                              |
|--------------------------------------|-----------------------|-------------------------------------------------------|
| Sales Invoice submitted              | Register              | `/taxpayer/api/InvoiceExternalService_v6`             |
| Resend of a registered invoice       | Edit (`isUpdate=true`)| `/taxpayer/api/InvoiceExternalService_v6`             |
| Amended invoice (original registered)| Correction (`sub=2`)  | `/taxpayer/api/InvoiceExternalService_v6`             |
| Credit Note / `is_return=1`          | Return (`sub=4`)      | `/taxpayer/api/InvoiceExternalService_v6`             |
| Cancel — status pre-queue (1/2/3/4)  | Delete                | `/taxpayer/api/InvoiceExternalService_v6/DeleteByUniqueId/` |
| Cancel — status 14 (in Karpoosheh)   | Void (ابطال)          | `/taxpayer/api/InvoiceExternalService_v6/InvoiceRevok`|
| Item registration                    | Commodity             | `/taxpayer/api/CommodityServiceExternalService`       |
| Credit payment received              | Payment               | `/taxpayer/api/InvoicePaymentTerminal`                |

## Install

```bash
bench get-app kariyahesab_integration https://gitlab.milanpars.com/salami/kariyahesab_integration.git
bench --site yoursite.local install-app kariyahesab_integration
bench --site yoursite.local migrate
```

Then open the **KariyaHesab** workspace → **KariyaHesab Settings**, fill in the
credentials, run **Test Connection**, register your Items (**Register All Items**),
and enable **Auto Send on Submit** if desired.

## Response interpretation is pluggable

All response interpretation lives in a single module —
`kariyahesab_integration/client/response_parser.py` — calibrated to the real Kisan
envelope (`{data, error, message}`, per-row status 1/2/3, `trakingId`/`trackingId`
spellings). If the vendor changes the contract, update only that file; the client,
retry, scheduler, logging and UI are unaffected.

## CI

`.gitlab-ci.yml` runs a fast pure-Python pytest suite on every push, plus a full
ERPNext 16 integration job (`frappe/bench:latest` image, MariaDB + Redis services)
that builds a bench, installs the app on a fresh site, migrates and runs
`bench run-tests`.

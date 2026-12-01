app_name = "kariyahesab_integration"
app_title = "KariyaHesab Integration"
app_publisher = "Milanpars"
app_description = "Native ERPNext Accounting extension that syncs Sales Invoices to the KariyaHesab API."
app_email = "aydineren1986@gmail.com"
app_license = "MIT"

# ------------------------------------------------------------------------------
# Assets injected into ERPNext (extends the Accounting module's Sales Invoice form)
# ------------------------------------------------------------------------------
doctype_js = {
    "Sales Invoice": "public/js/sales_invoice.js",
    "Item": "public/js/item.js",
    "Customer": "public/js/customer.js",
}

# ------------------------------------------------------------------------------
# Install / migrate hooks
# ------------------------------------------------------------------------------
after_install = "kariyahesab_integration.setup.install.after_install"
after_migrate = "kariyahesab_integration.setup.install.after_install"
before_uninstall = "kariyahesab_integration.setup.uninstall.before_uninstall"

# ------------------------------------------------------------------------------
# Document events — react to Sales Invoice lifecycle
# ------------------------------------------------------------------------------
doc_events = {
    "Sales Invoice": {
        "on_submit": "kariyahesab_integration.overrides.sales_invoice.on_submit",
        "on_cancel": "kariyahesab_integration.overrides.sales_invoice.on_cancel",
    },
}

# ------------------------------------------------------------------------------
# Scheduler
# ------------------------------------------------------------------------------
# We register an hourly *tick*. The tick reads `KariyaHesab Settings.sync_cron`
# (default daily 00:00) and decides — via croniter — whether a sweep is due since
# the last run. This makes the cadence fully configurable from the UI without
# touching code, while keeping a single static entry here.
scheduler_events = {
    "cron": {
        "0 * * * *": [
            "kariyahesab_integration.sync.scheduler.tick",
            "kariyahesab_integration.sync.scheduler.poll_pending",
        ],
    },
}

# ------------------------------------------------------------------------------
# Fixtures: ship the custom fields we add to ERPNext doctypes
# ------------------------------------------------------------------------------
fixtures = [
    {
        "dt": "Custom Field",
        "filters": [["name", "like", "%kariya%"]],
    },
]

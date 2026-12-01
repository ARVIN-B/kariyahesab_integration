frappe.query_reports["KariyaHesab Unsent Invoices"] = {
    filters: [
        { fieldname: "from_date", label: __("From Date"), fieldtype: "Date" },
        { fieldname: "to_date", label: __("To Date"), fieldtype: "Date" },
        { fieldname: "customer", label: __("Customer"), fieldtype: "Link", options: "Customer" },
        { fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company" },
        {
            fieldname: "status",
            label: __("Status"),
            fieldtype: "Select",
            options: ["", "Not Sent", "Failed", "Retrying"].join("\n"),
        },
        { fieldname: "min_retries", label: __("Min Retry Count"), fieldtype: "Int" },
    ],

    onload(report) {
        // Bulk action: "Send Selected"
        report.page.add_inner_button(__("Send Selected"), () => {
            const selected = get_checked_invoices(report);
            if (!selected.length) {
                frappe.msgprint(__("Select at least one invoice (use the row checkboxes)."));
                return;
            }
            frappe.confirm(
                __("Send {0} selected invoice(s) to KariyaHesab?", [selected.length]),
                () => {
                    frappe.call({
                        method: "kariyahesab_integration.api.send_invoices",
                        args: { invoice_names: selected },
                        freeze: true,
                        freeze_message: __("Enqueuing selected invoices..."),
                        callback: (r) => {
                            frappe.show_alert({
                                message: __("Enqueued {0} invoice(s).", [(r.message || {}).enqueued || 0]),
                                indicator: "blue",
                            });
                            setTimeout(() => report.refresh(), 1500);
                        },
                    });
                }
            );
        });

        // Per-row "Send" button (delegated click handler on the rendered datatable).
        $(report.page.wrapper).on("click", ".kariya-send-row", function () {
            const invoice = $(this).attr("data-invoice");
            frappe.call({
                method: "kariyahesab_integration.api.send_invoice",
                args: { invoice_name: invoice },
                freeze: true,
                freeze_message: __("Sending {0}...", [invoice]),
                callback: (r) => {
                    const res = r.message || {};
                    frappe.show_alert({
                        message: `${invoice}: ${res.summary || res.status || res.error || "done"}`,
                        indicator: res.status === "Sent Successfully" ? "green" : "red",
                    });
                    setTimeout(() => report.refresh(), 1200);
                },
            });
        });
    },
};

function get_checked_invoices(report) {
    // Read checked rows from the datatable; fall back to empty list.
    const dt = report.datatable;
    if (!dt || !dt.rowmanager) return [];
    const checked = dt.rowmanager.getCheckedRows ? dt.rowmanager.getCheckedRows() : [];
    return (checked || [])
        .map((idx) => {
            const row = report.data[idx];
            return row ? row.invoice : null;
        })
        .filter(Boolean);
}

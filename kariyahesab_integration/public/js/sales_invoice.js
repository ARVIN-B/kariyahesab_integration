frappe.ui.form.on("Sales Invoice", {
    refresh(frm) {
        if (frm.doc.docstatus !== 1) {
            return;
        }

        const status = frm.doc.kariya_sync_status || "Not Sent";
        const colors = {
            "Not Sent": "gray",
            "Queued": "blue",
            "Sending": "orange",
            "Sent Successfully": "green",
            "Failed": "red",
            "Retrying": "yellow",
            "Voided": "gray",
        };
        frm.dashboard.add_indicator(
            __("KariyaHesab: {0}", [__(status)]),
            colors[status] || "gray"
        );

        if (frm.doc.kariya_status_title) {
            frm.dashboard.add_indicator(
                __("Modian: {0}", [frm.doc.kariya_status_title]),
                frm.doc.kariya_status_code === 14 ? "green" : "blue"
            );
        }

        const alreadySent = status === "Sent Successfully";
        const label = alreadySent ? __("Resend to KariyaHesab") : __("Send to KariyaHesab");

        // Dry-run preview: show the exact payload + accounting-control results, no send.
        frm.add_custom_button(__("Preview / Validate"), () => {
            frappe.call({
                method: "kariyahesab_integration.api.preview_invoice",
                args: { invoice_name: frm.doc.name },
                freeze: true,
                callback: (r) => {
                    const res = r.message || {};
                    const errs = (res.errors || []).map((e) => "❌ " + e.message).join("<br>");
                    const warns = (res.warnings || []).map((w) => "⚠️ " + w.message).join("<br>");
                    const head = res.ok
                        ? `<b style="color:green">Passed controls</b>`
                        : `<b style="color:red">Blocked by controls</b>`;
                    frappe.msgprint({
                        title: __("KariyaHesab Preview ({0})", [res.subject || ""]),
                        message: `${head}<br>${errs}<br>${warns}<hr><pre style="max-height:340px;overflow:auto">`
                            + frappe.utils.escape_html(JSON.stringify(res.payload, null, 2)) + "</pre>",
                        indicator: res.ok ? "green" : "red",
                    });
                },
            });
        }, __("KariyaHesab"));

        if (alreadySent && frm.doc.kariya_factornum) {
            // Credit / cash+credit invoices: register follow-up payments (نسیه).
            frm.add_custom_button(__("Register Payment"), () => {
                const d = new frappe.ui.Dialog({
                    title: __("Register Payment with KariyaHesab"),
                    fields: [
                        {
                            fieldname: "payment_method", fieldtype: "Select", reqd: 1,
                            label: __("Payment Method"),
                            options: [
                                { value: "1", label: __("Cheque") },
                                { value: "2", label: __("Barter") },
                                { value: "3", label: __("Cash") },
                                { value: "4", label: __("POS") },
                                { value: "5", label: __("Internet Gateway") },
                                { value: "6", label: __("Card to Card") },
                                { value: "7", label: __("Account Transfer") },
                            ],
                            default: "7",
                        },
                        { fieldname: "payment_amount", fieldtype: "Currency", reqd: 1,
                          label: __("Amount (Rial)") },
                        { fieldname: "payment_date", fieldtype: "Date", reqd: 1,
                          label: __("Payment Date"), default: frappe.datetime.get_today() },
                        { fieldname: "reference_number", fieldtype: "Data",
                          label: __("Reference Number") },
                    ],
                    primary_action_label: __("Register"),
                    primary_action(values) {
                        d.hide();
                        frappe.call({
                            method: "kariyahesab_integration.api.register_payment",
                            args: {
                                invoice_name: frm.doc.name,
                                payment: {
                                    paymentMethod: parseInt(values.payment_method),
                                    paymentAmount: values.payment_amount,
                                    paymentDate: values.payment_date,
                                    paymentReferenceNumber: values.reference_number || "",
                                },
                            },
                            freeze: true,
                            callback: (r) => {
                                const res = r.message || {};
                                frappe.msgprint({
                                    title: __("KariyaHesab Payment"),
                                    message: res.summary || res.error || res.status,
                                    indicator: res.status === "ok" ? "green" : "red",
                                });
                            },
                        });
                    },
                });
                d.show();
            }, __("KariyaHesab"));
        }

        if (alreadySent) {
            frm.add_custom_button(__("Check Modian Status"), () => {
                frappe.call({
                    method: "kariyahesab_integration.api.inquire_invoice",
                    args: { invoice_name: frm.doc.name },
                    freeze: true,
                    callback: (r) => {
                        const res = r.message || {};
                        frappe.show_alert({
                            message: __("Modian status: {0}", [res.status_title || res.status || "?"]),
                            indicator: "blue",
                        });
                        frm.reload_doc();
                    },
                });
            }, __("KariyaHesab"));
        }

        frm.add_custom_button(label, () => {
            const doSend = (force) => {
                frappe.call({
                    method: "kariyahesab_integration.api.send_invoice",
                    args: { invoice_name: frm.doc.name, force: force ? 1 : 0 },
                    freeze: true,
                    freeze_message: __("Sending to KariyaHesab..."),
                    callback: (r) => {
                        const res = r.message || {};
                        const ok = res.status === "Sent Successfully";
                        frappe.msgprint({
                            title: __("KariyaHesab"),
                            message: res.summary || res.reason || res.error || res.status || __("Done"),
                            indicator: ok ? "green" : "red",
                        });
                        frm.reload_doc();
                    },
                });
            };

            if (alreadySent) {
                frappe.confirm(
                    __("This invoice is already marked Sent. Resend anyway?"),
                    () => doSend(true)
                );
            } else {
                doSend(false);
            }
        }, __("KariyaHesab"));
    },
});

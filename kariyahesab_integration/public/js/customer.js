frappe.ui.form.on("Customer", {
    refresh(frm) {
        if (frm.is_new()) {
            return;
        }
        frm.add_custom_button(__("Validate Buyer"), () => {
            frappe.call({
                method: "kariyahesab_integration.api.inquire_buyer",
                args: { customer: frm.doc.name },
                freeze: true,
                freeze_message: __("Checking buyer with KariyaHesab..."),
                callback: (r) => {
                    const res = r.message || {};
                    const u = res.user || {};
                    const detail = u.nationalCode
                        ? `${u.firstName || ""} ${u.lastName || ""} ${u.companyName || ""}<br>` +
                          `${__("National Code")}: ${u.nationalCode || "-"} · ` +
                          `${__("Postal Code")}: ${u.postalCode || "-"}`
                        : (res.message || __("No matching buyer found."));
                    frappe.msgprint({
                        title: __("KariyaHesab Buyer Inquiry"),
                        message: detail,
                        indicator: res.ok ? "green" : "red",
                    });
                },
            });
        }, __("KariyaHesab"));
    },
});

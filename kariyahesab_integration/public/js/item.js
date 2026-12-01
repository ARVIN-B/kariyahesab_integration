frappe.ui.form.on("Item", {
    refresh(frm) {
        if (frm.is_new()) {
            return;
        }
        frm.add_custom_button(__("Register in KariyaHesab"), () => {
            frappe.call({
                method: "kariyahesab_integration.api.register_items",
                args: { item_codes: [frm.doc.name] },
                freeze: true,
                freeze_message: __("Registering commodity..."),
                callback: (r) => {
                    const res = r.message || {};
                    const ok = (res.registered || []).length > 0;
                    let msg;
                    if (ok) {
                        msg = __("Commodity registered: {0}", [res.registered.join(", ")]);
                    } else if ((res.skipped || []).length) {
                        msg = res.skipped.map((s) => `${s.item}: ${s.reason}`).join("<br>");
                    } else {
                        msg = (res.failed || [])
                            .map((f) => `${f.commodityCode || ""}: ${f.error || ""}`)
                            .join("<br>") || __("Registration failed");
                    }
                    frappe.msgprint({
                        title: __("KariyaHesab"),
                        message: msg,
                        indicator: ok ? "green" : "red",
                    });
                },
            });
        }, __("KariyaHesab"));
    },
});

frappe.ui.form.on("KariyaHesab Settings", {
    refresh(frm) {
        frm.add_custom_button(__("Run Sync Now"), () => {
            frappe.call({
                method: "kariyahesab_integration.api.run_sync_now",
                freeze: true,
                freeze_message: __("Enqueuing eligible invoices..."),
                callback: (r) => {
                    if (r.message) {
                        frappe.msgprint({
                            title: __("Sync Enqueued"),
                            message: __("Enqueued {0} invoice(s) for synchronization.", [r.message.enqueued]),
                            indicator: "blue",
                        });
                    }
                },
            });
        });

        frm.add_custom_button(__("Seed Code Tables"), () => {
            frappe.call({
                method: "kariyahesab_integration.api.seed_code_tables",
                freeze: true,
                freeze_message: __("Seeding currency / UOM / country / city mappings..."),
                callback: (r) => {
                    if (r.message) {
                        frappe.msgprint({
                            title: __("Code Tables Seeded"),
                            message: "<pre>" + JSON.stringify(r.message, null, 2) + "</pre>",
                            indicator: "green",
                        });
                    }
                },
            });
        });

        frm.add_custom_button(__("Register All Items"), () => {
            frappe.confirm(
                __("Register every enabled Item that has a 13-digit Stuff Id as a commodity in KariyaHesab?"),
                () => {
                    frappe.call({
                        method: "kariyahesab_integration.api.register_all_items",
                        freeze: true,
                        callback: (r) => {
                            frappe.msgprint({
                                title: __("Commodity Registration"),
                                message: __("Enqueued {0} item(s). Check the Sync Log for results.",
                                    [(r.message || {}).enqueued || 0]),
                                indicator: "blue",
                            });
                        },
                    });
                }
            );
        });

        frm.add_custom_button(__("Test Connection"), () => {
            frappe.call({
                method: "kariyahesab_integration.api.test_connection",
                freeze: true,
                callback: (r) => {
                    if (r.message) {
                        frappe.msgprint({
                            title: __("Connection Test"),
                            message: r.message.summary,
                            indicator: r.message.ok ? "green" : "red",
                        });
                    }
                },
            });
        });
    },
});

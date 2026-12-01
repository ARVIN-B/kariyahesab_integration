frappe.query_reports["KariyaHesab Reconciliation"] = {
    filters: [
        {
            fieldname: "stuck_hours",
            label: __("Stuck After (hours)"),
            fieldtype: "Int",
            default: 24,
        },
        { fieldname: "customer", label: __("Customer"), fieldtype: "Link", options: "Customer" },
        { fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company" },
    ],

    formatter(value, row, column, data, default_formatter) {
        value = default_formatter(value, row, column, data);
        if (column.fieldname === "severity" && data) {
            const color = data.severity === "Critical" ? "red" : "orange";
            value = `<span style="color:${color};font-weight:600">${data.severity}</span>`;
        }
        return value;
    },
};

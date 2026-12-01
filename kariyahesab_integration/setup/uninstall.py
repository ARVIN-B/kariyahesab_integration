"""Clean removal: strip everything this app added to *stock* ERPNext doctypes.

The app's own DocTypes (Settings, Sync Log, City, Unit Type, Money Type, reports,
workspace) are dropped automatically when the app/module is uninstalled. What does NOT go
away automatically are the **Custom Fields** and **Property Setters** we added to native
doctypes (Sales Invoice, Customer, Item, UOM, Currency, Country, Sales Invoice Item).

`before_uninstall` removes them so `bench uninstall-app kariyahesab_integration` leaves
ERPNext exactly as it was — no orphan `kariya_*` columns, no breakage.
"""

import frappe

# Native doctypes we added fields to (for targeted, safe cleanup).
TARGET_DOCTYPES = [
    "Sales Invoice", "Sales Invoice Item", "Customer", "Item",
    "UOM", "Currency", "Country",
]


def before_uninstall():
    _delete_custom_fields()
    _delete_property_setters()
    frappe.db.commit()


def _delete_custom_fields():
    names = frappe.get_all(
        "Custom Field",
        filters={"dt": ["in", TARGET_DOCTYPES], "fieldname": ["like", "kariya\\_%"]},
        pluck="name",
    )
    for name in names:
        frappe.delete_doc("Custom Field", name, ignore_permissions=True, force=True)


def _delete_property_setters():
    # We don't create property setters today, but clean any that ever get added under our prefix.
    names = frappe.get_all(
        "Property Setter",
        filters={"doc_type": ["in", TARGET_DOCTYPES], "field_name": ["like", "kariya\\_%"]},
        pluck="name",
    )
    for name in names:
        frappe.delete_doc("Property Setter", name, ignore_permissions=True, force=True)

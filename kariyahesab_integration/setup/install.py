"""Install/migrate hook: create the custom fields KariyaHesab needs on ERPNext doctypes.

Idempotent — safe to run on every migrate.
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from kariyahesab_integration.sync.status import SyncStatus


def after_install():
    _create_custom_fields()
    _seed_code_tables()


def _seed_code_tables():
    """Seed reference mappings (best-effort; never block install/migrate)."""
    try:
        from kariyahesab_integration.setup.seed import seed_all
        seed_all()
    except Exception:
        frappe.log_error(frappe.get_traceback(), "KariyaHesab code-table seeding failed")


def _create_custom_fields():
    status_options = "\n".join([""] + SyncStatus.all())

    custom_fields = {
        "Sales Invoice": [
            {"fieldname": "kariya_section", "label": "KariyaHesab / Modian", "fieldtype": "Section Break",
             "insert_after": "remarks", "collapsible": 1},
            {"fieldname": "kariya_sync_status", "label": "Sync Status", "fieldtype": "Select",
             "options": status_options, "default": SyncStatus.NOT_SENT, "insert_after": "kariya_section",
             "read_only": 1, "in_list_view": 1, "in_standard_filter": 1, "allow_on_submit": 1, "no_copy": 1},
            {"fieldname": "kariya_factornum", "label": "Tax Serial Number", "fieldtype": "Data",
             "insert_after": "kariya_sync_status", "read_only": 1, "allow_on_submit": 1, "no_copy": 1,
             "description": "22-char Modian tax serial number, assigned on success."},
            {"fieldname": "kariya_unique_id", "label": "Unique Id (GUID)", "fieldtype": "Data",
             "insert_after": "kariya_factornum", "read_only": 1, "allow_on_submit": 1, "no_copy": 1},
            {"fieldname": "kariya_tracking_id", "label": "Tracking Id", "fieldtype": "Data",
             "insert_after": "kariya_unique_id", "read_only": 1, "allow_on_submit": 1, "no_copy": 1},
            {"fieldname": "kariya_col", "fieldtype": "Column Break", "insert_after": "kariya_tracking_id"},
            {"fieldname": "kariya_invoice_type", "label": "Invoice Type", "fieldtype": "Select",
             "options": "\n1\n2", "insert_after": "kariya_col", "allow_on_submit": 1,
             "description": "List 4: 1 = with buyer info, 2 = consumer. Blank uses Settings default."},
            {"fieldname": "kariya_invoice_pattern", "label": "Invoice Pattern", "fieldtype": "Select",
             "options": "\n1\n2\n3\n4\n5\n6\n7\n8\n9\n11\n13\n14", "insert_after": "kariya_invoice_type",
             "allow_on_submit": 1, "description": "List 5 (الگو). Blank uses Settings default."},
            {"fieldname": "kariya_status_code", "label": "Modian Status Code", "fieldtype": "Int",
             "insert_after": "kariya_invoice_pattern", "read_only": 1, "allow_on_submit": 1, "no_copy": 1},
            {"fieldname": "kariya_status_title", "label": "Modian Status", "fieldtype": "Data",
             "insert_after": "kariya_status_code", "read_only": 1, "allow_on_submit": 1, "no_copy": 1},
            {"fieldname": "kariya_retry_count", "label": "Retry Count", "fieldtype": "Int",
             "insert_after": "kariya_status_title", "read_only": 1, "allow_on_submit": 1, "no_copy": 1},
            {"fieldname": "kariya_last_sync_time", "label": "Last Sync Time", "fieldtype": "Datetime",
             "insert_after": "kariya_retry_count", "read_only": 1, "allow_on_submit": 1, "no_copy": 1},
            {"fieldname": "kariya_last_error", "label": "Last Error", "fieldtype": "Small Text",
             "insert_after": "kariya_last_sync_time", "read_only": 1, "allow_on_submit": 1, "no_copy": 1},
        ],
        "Customer": [
            {"fieldname": "kariya_section", "label": "KariyaHesab / Modian", "fieldtype": "Section Break",
             "insert_after": "tax_id", "collapsible": 1},
            {"fieldname": "kariya_meli", "label": "National / Economic ID (کد/شناسه ملی)", "fieldtype": "Data",
             "insert_after": "kariya_section"},
            {"fieldname": "kariya_buyer_type", "label": "Buyer Type", "fieldtype": "Select",
             "options": "\n1\n2\n3\n4", "insert_after": "kariya_meli",
             "description": "List 9: 1 individual, 2 legal, 3 civil partnership, 4 foreign national."},
            {"fieldname": "kariya_col", "fieldtype": "Column Break", "insert_after": "kariya_buyer_type"},
            {"fieldname": "kariya_economic_code", "label": "Economic Code", "fieldtype": "Data",
             "insert_after": "kariya_col"},
            {"fieldname": "kariya_postal_code", "label": "Postal Code", "fieldtype": "Data",
             "insert_after": "kariya_economic_code"},
        ],
        "Item": [
            {"fieldname": "kariya_section", "label": "KariyaHesab / Modian", "fieldtype": "Section Break",
             "insert_after": "item_group", "collapsible": 1},
            {"fieldname": "kariya_kalacode", "label": "Commodity Code (internal)", "fieldtype": "Data",
             "insert_after": "kariya_section",
             "description": "Seller's internal commodity code registered in Kisan (commodityCode)."},
            {"fieldname": "kariya_stuff_id", "label": "Stuff Id (13-digit)", "fieldtype": "Data",
             "insert_after": "kariya_kalacode",
             "description": "13-digit national goods/service id (stuffid.tax.gov.ir)."},
            {"fieldname": "kariya_col", "fieldtype": "Column Break", "insert_after": "kariya_stuff_id"},
            {"fieldname": "kariya_unit_type", "label": "Unit Type", "fieldtype": "Link",
             "options": "KariyaHesab Unit Type", "insert_after": "kariya_col",
             "description": "Unit of measure code (unittype table, e.g. kg = 164)."},
            {"fieldname": "kariya_tax_percent", "label": "Default VAT %", "fieldtype": "Float",
             "insert_after": "kariya_unit_type"},
        ],
        # --- reference-data mapping on native masters -------------------------
        "UOM": [
            {"fieldname": "kariya_unit_type", "label": "KariyaHesab Unit Type", "fieldtype": "Link",
             "options": "KariyaHesab Unit Type", "insert_after": "enabled",
             "description": "Unit code from the unittype table (e.g. each=1627, kg=164)."},
        ],
        "Currency": [
            {"fieldname": "kariya_money_type", "label": "KariyaHesab Money Type Code", "fieldtype": "Int",
             "insert_after": "enabled",
             "description": "Code from the moneytype table (e.g. IRR=364, USD=840). Auto-seeded by ISO."},
        ],
        "Country": [
            {"fieldname": "kariya_country_code", "label": "KariyaHesab Country Code", "fieldtype": "Data",
             "insert_after": "code", "description": "Numeric country code (country sheet, e.g. Iran=033)."},
        ],
    }

    # Mirror the item-level fields onto the Sales Invoice Item child rows so the builder can read them.
    custom_fields["Sales Invoice Item"] = [
        {"fieldname": "kariya_kalacode", "label": "Commodity Code", "fieldtype": "Data",
         "insert_after": "item_code", "fetch_from": "item_code.kariya_kalacode", "read_only": 0},
        {"fieldname": "kariya_stuff_id", "label": "Stuff Id", "fieldtype": "Data",
         "insert_after": "kariya_kalacode", "fetch_from": "item_code.kariya_stuff_id", "read_only": 0},
        {"fieldname": "kariya_unit_type", "label": "Unit Type", "fieldtype": "Link",
         "options": "KariyaHesab Unit Type", "insert_after": "kariya_stuff_id",
         "fetch_from": "item_code.kariya_unit_type", "read_only": 0},
        {"fieldname": "kariya_tax_percent", "label": "VAT %", "fieldtype": "Float",
         "insert_after": "kariya_unit_type", "fetch_from": "item_code.kariya_tax_percent", "read_only": 0},
        # Gold pattern (3)
        {"fieldname": "kariya_construction_wages", "label": "Construction Wages", "fieldtype": "Currency",
         "insert_after": "kariya_tax_percent"},
        {"fieldname": "kariya_sale_profit", "label": "Sale Profit", "fieldtype": "Currency",
         "insert_after": "kariya_construction_wages"},
        {"fieldname": "kariya_broker_commission", "label": "Broker Commission", "fieldtype": "Currency",
         "insert_after": "kariya_sale_profit"},
        {"fieldname": "kariya_cutie", "label": "Karat / Purity", "fieldtype": "Data",
         "insert_after": "kariya_broker_commission"},
        # Export pattern (7)
        {"fieldname": "kariya_stuff_irr_value", "label": "Stuff IRR Value", "fieldtype": "Currency",
         "insert_after": "kariya_cutie"},
        {"fieldname": "kariya_stuff_currency_value", "label": "Stuff Currency Value", "fieldtype": "Float",
         "insert_after": "kariya_stuff_irr_value"},
        {"fieldname": "kariya_net_weight", "label": "Net Weight", "fieldtype": "Float",
         "insert_after": "kariya_stuff_currency_value"},
    ]

    # Export (7) header fields
    custom_fields["Sales Invoice"].extend([
        {"fieldname": "kariya_export_section", "label": "KariyaHesab — Export", "fieldtype": "Section Break",
         "insert_after": "kariya_last_error", "collapsible": 1},
        {"fieldname": "kariya_seller_customs_license", "label": "Seller Customs License No.",
         "fieldtype": "Data", "insert_after": "kariya_export_section"},
        {"fieldname": "kariya_seller_customs_decl", "label": "Seller Customs Declaration No.",
         "fieldtype": "Data", "insert_after": "kariya_seller_customs_license"},
        {"fieldname": "kariya_cottage_number", "label": "Customs Cottage Number", "fieldtype": "Data",
         "insert_after": "kariya_seller_customs_decl"},
        {"fieldname": "kariya_cottage_date", "label": "Customs Cottage Date", "fieldtype": "Date",
         "insert_after": "kariya_cottage_number"},
        # Waybill (8) header fields
        {"fieldname": "kariya_waybill_section", "label": "KariyaHesab — Waybill", "fieldtype": "Section Break",
         "insert_after": "kariya_cottage_date", "collapsible": 1},
        {"fieldname": "kariya_lading_number", "label": "Lading Number", "fieldtype": "Data",
         "insert_after": "kariya_waybill_section"},
        {"fieldname": "kariya_lading_type", "label": "Lading Type", "fieldtype": "Select",
         "options": "\n1\n2\n3\n4", "insert_after": "kariya_lading_number",
         "description": "1 road, 2 rail, 3 air, 4 sea."},
        {"fieldname": "kariya_total_net_weight", "label": "Total Net Weight", "fieldtype": "Float",
         "insert_after": "kariya_lading_type"},
        {"fieldname": "kariya_carrier_number", "label": "Carrier/Fleet Number", "fieldtype": "Data",
         "insert_after": "kariya_total_net_weight"},
        {"fieldname": "kariya_wb_col", "fieldtype": "Column Break", "insert_after": "kariya_carrier_number"},
        {"fieldname": "kariya_transmitter_code", "label": "Transmitter National Code", "fieldtype": "Data",
         "insert_after": "kariya_wb_col"},
        {"fieldname": "kariya_receiver_code", "label": "Receiver National Code", "fieldtype": "Data",
         "insert_after": "kariya_transmitter_code"},
        {"fieldname": "kariya_driver_code", "label": "Driver National Code", "fieldtype": "Data",
         "insert_after": "kariya_receiver_code"},
        {"fieldname": "kariya_origin_country", "label": "Origin Country", "fieldtype": "Link",
         "options": "Country", "insert_after": "kariya_driver_code"},
        {"fieldname": "kariya_origin_city", "label": "Origin City", "fieldtype": "Link",
         "options": "KariyaHesab City", "insert_after": "kariya_origin_country"},
        {"fieldname": "kariya_dest_country", "label": "Destination Country", "fieldtype": "Link",
         "options": "Country", "insert_after": "kariya_origin_city"},
        {"fieldname": "kariya_dest_city", "label": "Destination City", "fieldtype": "Link",
         "options": "KariyaHesab City", "insert_after": "kariya_dest_country"},
        {"fieldname": "kariya_ref_lading_number", "label": "Reference Lading Number", "fieldtype": "Data",
         "insert_after": "kariya_dest_city"},
    ])

    create_custom_fields(custom_fields, update=True)
    frappe.db.commit()

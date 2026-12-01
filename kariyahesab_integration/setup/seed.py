"""Seed KariyaHesab code-table mappings from the shipped CSVs.

Source CSVs live in ``kariyahesab_integration/data/code_tables/`` (exported from the official
`پیوست .xlsx`). This populates:
  * Currency.kariya_money_type  — matched by ISO (reliable; moneytype sheet has an ISO column)
  * UOM.kariya_unit_type        — matched via a small built-in name map for common ERPNext UOMs
  * Country.kariya_country_code — best-effort match by English name
  * KariyaHesab City            — full lookup table (waybill origin/destination)

Idempotent: re-running updates existing values and inserts missing City rows. Unmatched
masters are left blank and counted in the returned summary (the user fills those in manually).
"""

from __future__ import annotations

import csv
import os

import frappe

# Common ERPNext UOM name -> unittype code (the rest are mapped manually on the UOM master).
UOM_NAME_TO_CODE = {
    "nos": 1627, "unit": 1627, "each": 1627, "pcs": 1627, "piece": 1627,
    "kg": 164, "kilogram": 164, "gram": 164,
    "meter": 165, "metre": 165, "m": 165,
    "litre": 1637, "liter": 1637, "l": 1637,
    "box": 1613, "set": 1619, "pair": 1620,
    "square meter": 1645, "cubic meter": 1647,
    "ton": 16105, "centimeter": 16115, "kilometer": 16122, "millimeter": 16101,
    "milliliter": 16100,
}


def _csv_path(name: str) -> str:
    base = frappe.get_app_path("kariyahesab_integration", "data", "code_tables")
    return os.path.join(base, name)


def _rows(name: str):
    path = _csv_path(name)
    if not os.path.exists(path):
        frappe.throw(f"Code table not found: {path}")
    with open(path, encoding="utf-8") as f:
        reader = csv.reader(f)
        rows = list(reader)
    return rows[1:]  # skip header


def seed_all() -> dict:
    # Reference lists first (UOM mapping links to KariyaHesab Unit Type).
    summary = {
        "unit_type": seed_unit_type(),
        "money_type": seed_money_type(),
        "currency": seed_currency(),
        "uom": seed_uom(),
        "country": seed_country(),
        "city": seed_city(),
    }
    frappe.db.commit()
    return summary


def _seed_lookup(doctype, csv_name, fields, code_col=0) -> dict:
    """Generic seeding for a code/title lookup DocType. Idempotent."""
    inserted = updated = 0
    existing = set(frappe.get_all(doctype, pluck="name"))
    code_field = fields[0]
    for r in _rows(csv_name):
        if len(r) <= code_col or not str(r[code_col]).strip():
            continue
        values = {f: (str(r[i]).strip() if i < len(r) and r[i] is not None else "")
                  for i, f in enumerate(fields)}
        code = values[code_field]
        if code in existing:
            current = frappe.db.get_value(doctype, code, list(values.keys()), as_dict=True) or {}
            changed = {k: v for k, v in values.items() if (current.get(k) or "") != v}
            if changed:
                frappe.db.set_value(doctype, code, changed, update_modified=False)
                updated += 1
            continue
        frappe.get_doc(dict(doctype=doctype, **values)).insert(ignore_permissions=True)
        inserted += 1
    return {"inserted": inserted, "updated": updated}


# --- Unit Type reference list (unittype cols: code, title) ------------------------
def seed_unit_type() -> dict:
    return _seed_lookup("KariyaHesab Unit Type", "unittype.csv", ["unit_code", "unit_title"])


# --- Money Type reference list (moneytype cols: iso, code, title, regions) --------
def seed_money_type() -> dict:
    inserted = updated = 0
    existing = set(frappe.get_all("KariyaHesab Money Type", pluck="name"))
    for r in _rows("moneytype.csv"):
        if len(r) < 3 or not str(r[1]).strip():
            continue
        code, iso, title = str(r[1]).strip(), str(r[0]).strip(), str(r[2]).strip()
        if code in existing:
            cur = frappe.db.get_value("KariyaHesab Money Type", code, ["iso_code", "money_title"],
                                      as_dict=True) or {}
            if (cur.get("iso_code") or "") != iso or (cur.get("money_title") or "") != title:
                frappe.db.set_value("KariyaHesab Money Type", code,
                                    {"iso_code": iso, "money_title": title}, update_modified=False)
                updated += 1
            continue
        frappe.get_doc({"doctype": "KariyaHesab Money Type", "money_code": code,
                        "iso_code": iso, "money_title": title}).insert(ignore_permissions=True)
        inserted += 1
    return {"inserted": inserted, "updated": updated}


# --- Currency: match by ISO (moneytype cols: iso, code, title, regions) ----------
def seed_currency() -> dict:
    matched = 0
    iso_to_code = {r[0].strip().upper(): r[1] for r in _rows("moneytype.csv") if r[0]}
    for cur in frappe.get_all("Currency", pluck="name"):
        code = iso_to_code.get(cur.strip().upper())
        if code:
            frappe.db.set_value("Currency", cur, "kariya_money_type", int(code), update_modified=False)
            matched += 1
    return {"matched": matched, "available": len(iso_to_code)}


# --- UOM: built-in name map -------------------------------------------------------
def seed_uom() -> dict:
    """Map common ERPNext UOMs to the KariyaHesab Unit Type link (stored as the code string)."""
    matched = 0
    for uom in frappe.get_all("UOM", pluck="name"):
        code = UOM_NAME_TO_CODE.get(uom.strip().lower())
        # Only set when the target Unit Type exists, so the Link stays valid.
        if code and frappe.db.exists("KariyaHesab Unit Type", str(code)):
            frappe.db.set_value("UOM", uom, "kariya_unit_type", str(code), update_modified=False)
            matched += 1
    return {"matched": matched, "mapped_names": len(UOM_NAME_TO_CODE)}


# --- Country: best-effort English-name match (cols: code, fa, en) -----------------
def seed_country() -> dict:
    matched = 0
    name_to_code = {}
    for r in _rows("country.csv"):
        if len(r) < 3 or not r[0]:
            continue
        # Normalise "IRAN(ISLAMIC REPUBLIC)" / "GERMANY,FEDERAL REPUBLIC OF" -> "iran"/"germany".
        # Split on the first '(' or ',' BEFORE stripping punctuation, then keep letters/spaces.
        en = r[2].strip()
        short = en.split("(")[0].split(",")[0]
        key = "".join(ch for ch in short if ch.isalpha() or ch == " ").strip().lower()
        if key:
            name_to_code.setdefault(key, r[0])
    for country in frappe.get_all("Country", pluck="name"):
        code = name_to_code.get(country.strip().lower())
        if code:
            frappe.db.set_value("Country", country, "kariya_country_code", code, update_modified=False)
            matched += 1
    return {"matched": matched, "available": len(name_to_code)}


# --- City: seed the lookup DocType (cols: code, title) ----------------------------
def seed_city() -> dict:
    inserted = updated = 0
    existing = set(frappe.get_all("KariyaHesab City", pluck="name"))
    for r in _rows("city.csv"):
        if len(r) < 2 or not str(r[0]).strip():
            continue
        code, name = str(r[0]).strip(), str(r[1]).strip()
        if code in existing:
            if frappe.db.get_value("KariyaHesab City", code, "city_name") != name:
                frappe.db.set_value("KariyaHesab City", code, "city_name", name, update_modified=False)
                updated += 1
            continue
        frappe.get_doc({"doctype": "KariyaHesab City", "city_code": code,
                        "city_name": name}).insert(ignore_permissions=True)
        inserted += 1
    return {"inserted": inserted, "updated": updated}

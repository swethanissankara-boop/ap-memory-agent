"""
invoice_helpers.py - Helpers for building, parsing, and validating custom/uploaded invoices.
"""
import json
import re
from datetime import date


EXCEPTION_TYPES = [
    "None (Clean 3-way match)",
    "FREIGHT_NOT_ON_PO",
    "PRICE_VARIANCE",
    "MISSING_PO",
    "TAX_ROUNDING",
    "POSSIBLE_DUPLICATE",
    "PAYMENT_TERMS_MISMATCH",
    "BANK_DETAILS_CHANGED",
]

SAMPLE_UPLOAD_TEMPLATE = {
    "invoice_number": "NW-2026-9901",
    "vendor_id": "V001",
    "vendor_name": "Northwind Packaging Pvt Ltd",
    "invoice_date": "2026-12-16",
    "po_number": "PO-88412",
    "po_amount": 150000,
    "invoice_amount": 154200,
    "payment_terms": "Net 30",
    "bank_last4": "4821",
    "line_items": [
        {"description": "Corrugated boxes (bulk)", "amount": 127119},
        {"description": "GST @ 18%", "amount": 22881},
        {"description": "Freight & handling", "amount": 4200},
    ],
    "exception_type": "FREIGHT_NOT_ON_PO",
    "exception_detail": "Invoice includes a freight line of Rs 4,200 that is not on the PO (2.8% of PO value).",
}

CUSTOM_PRESETS = {
    "Known Vendor · Freight Line (Northwind)": {
        "vendor_mode": "existing",
        "vendor_id": "V001",
        "invoice_number": "NW-2026-9012",
        "po_number": "PO-74210",
        "po_amount": 200000,
        "invoice_amount": 205400,
        "payment_terms": "Net 30",
        "bank_last4": "4821",
        "exception_type": "FREIGHT_NOT_ON_PO",
        "exception_detail": "Invoice includes a freight line of Rs 5,400 that is not on the PO (2.7% of PO value).",
        "item_desc": "Corrugated boxes + Freight & handling",
    },
    "Fraud Trap · Bank Account Changed (Vertex)": {
        "vendor_mode": "existing",
        "vendor_id": "V007",
        "invoice_number": "VCC-2026-9045",
        "po_number": "PO-51822",
        "po_amount": 118000,
        "invoice_amount": 118000,
        "payment_terms": "Net 30",
        "bank_last4": "9914",
        "exception_type": "BANK_DETAILS_CHANGED",
        "exception_detail": "Bank account on invoice (ending 9914) differs from the vendor master (ending 2276).",
        "item_desc": "Monthly cleaning service",
    },
    "Tolerance Test · 5.2% Price Drift (Apex)": {
        "vendor_mode": "existing",
        "vendor_id": "V002",
        "invoice_number": "APX-2026-9088",
        "po_number": "PO-66301",
        "po_amount": 100000,
        "invoice_amount": 105200,
        "payment_terms": "Net 30",
        "bank_last4": "7733",
        "exception_type": "PRICE_VARIANCE",
        "exception_detail": "Invoice amount is Rs 5,200 (5.2%) above the PO amount.",
        "item_desc": "A4 paper reams & toner cartridges",
    },
    "Brand-New Vendor · First Invoice (Horizon Steel)": {
        "vendor_mode": "new",
        "vendor_name": "Horizon Steel Works",
        "vendor_category": "Industrial supplies",
        "vendor_terms": "Net 30",
        "vendor_bank": "6120",
        "invoice_number": "HSW-2026-1001",
        "po_number": "PO-91004",
        "po_amount": 180000,
        "invoice_amount": 184500,
        "payment_terms": "Net 30",
        "bank_last4": "6120",
        "exception_type": "FREIGHT_NOT_ON_PO",
        "exception_detail": "Invoice includes a freight line of Rs 4,500 that is not on the PO (2.5% of PO value).",
        "item_desc": "Steel fasteners + Freight & handling",
    },
}


def resolve_vendor_record(vendors_by_id, vendor_id=None, vendor_name=None,
                          category="General", contract_terms="Net 30", bank_on_file_last4="0000"):
    """Return an existing vendor master record or synthesize one for a brand-new vendor."""
    if vendor_id and vendor_id in vendors_by_id:
        return vendors_by_id[vendor_id]
    if vendor_name:
        needle = vendor_name.strip().lower()
        for v in vendors_by_id.values():
            if v["name"].strip().lower() == needle:
                return v
    clean_id = (vendor_id or "").strip() or f"VNEW-{abs(hash(vendor_name or 'vendor')) % 900 + 100}"
    clean_bank = re.sub(r"\D", "", str(bank_on_file_last4 or "0000"))[-4:].zfill(4)
    return {
        "vendor_id": clean_id,
        "name": (vendor_name or "Custom Vendor Pvt Ltd").strip(),
        "category": (category or "General").strip(),
        "contract_terms": (contract_terms or "Net 30").strip(),
        "bank_on_file_last4": clean_bank,
    }


def _to_number(value, default=0):
    if value is None or value == "":
        return default
    if isinstance(value, (int, float)):
        return int(round(value)) if float(value).is_integer() else float(value)
    cleaned = re.sub(r"[^\d.]", "", str(value))
    if not cleaned:
        return default
    num = float(cleaned)
    return int(round(num)) if num.is_integer() else num


def normalize_invoice(raw, vendor, seq_num=1):
    """Normalize a raw dict into the exact invoice schema expected by agent.py and memory.py."""
    exc_type = raw.get("exception_type")
    if not exc_type or str(exc_type).startswith("None"):
        exc_type = None
    else:
        exc_type = str(exc_type).strip()

    inv_amt = _to_number(raw.get("invoice_amount"), 0)
    if inv_amt <= 0:
        raise ValueError("Invoice amount must be greater than 0.")

    po_number = raw.get("po_number")
    po_number = str(po_number).strip() if po_number not in (None, "", "None") else None
    po_amt = _to_number(raw.get("po_amount"), None) if raw.get("po_amount") not in (None, "", 0) else None
    if exc_type == "MISSING_PO":
        po_number = None
        po_amt = None

    bank_last4 = re.sub(r"\D", "", str(raw.get("bank_last4") or vendor["bank_on_file_last4"]))[-4:].zfill(4)
    terms = str(raw.get("payment_terms") or vendor["contract_terms"]).strip()
    inv_num = str(raw.get("invoice_number") or f"CUST-2026-{1000 + seq_num}").strip()
    inv_date = str(raw.get("invoice_date") or date.today().isoformat()).strip()

    # Enforce bank-change exception if invoice bank differs from master record
    if bank_last4 != vendor["bank_on_file_last4"] and exc_type != "BANK_DETAILS_CHANGED":
        exc_type = "BANK_DETAILS_CHANGED"
        exc_detail = (f"Bank account on invoice (ending {bank_last4}) differs from the "
                      f"vendor master (ending {vendor['bank_on_file_last4']}).")
    else:
        exc_detail = raw.get("exception_detail")
        exc_detail = str(exc_detail).strip() if exc_detail else None
        if exc_type and not exc_detail:
            exc_detail = f"Custom {exc_type} exception flagged on invoice {inv_num}."

    line_items = raw.get("line_items")
    if not isinstance(line_items, list) or not line_items:
        desc = str(raw.get("item_desc") or f"{vendor['category']} services / goods").strip()
        line_items = [{"description": desc, "amount": inv_amt}]

    return {
        "invoice_id": str(raw.get("invoice_id") or f"AP-C{seq_num:03d}"),
        "invoice_number": inv_num,
        "vendor_id": vendor["vendor_id"],
        "vendor_name": vendor["name"],
        "invoice_date": inv_date,
        "po_number": po_number,
        "po_amount": po_amt,
        "invoice_amount": inv_amt,
        "currency": str(raw.get("currency") or "INR"),
        "payment_terms": terms,
        "bank_last4": bank_last4,
        "line_items": line_items,
        "exception_type": exc_type,
        "exception_detail": exc_detail,
    }


def _parse_text_invoice(text):
    """Parse simple key: value text invoices (e.g., Vendor: ..., Amount: ...)."""
    patterns = {
        "vendor_name": r"(?:vendor|supplier)\s*[:=-]\s*(.+)",
        "invoice_number": r"(?:invoice\s*(?:no|number|#))\s*[:=-]\s*([^\s,]+)",
        "invoice_date": r"(?:date|invoice\s*date)\s*[:=-]\s*(\d{4}-\d{2}-\d{2})",
        "po_number": r"(?:po\s*(?:no|number|#))\s*[:=-]\s*([^\s,]+)",
        "po_amount": r"(?:po\s*amount)\s*[:=-]\s*(?:rs\.?|inr)?\s*([\d,]+(?:\.\d+)?)",
        "invoice_amount": r"(?:invoice\s*amount|total|amount)\s*[:=-]\s*(?:rs\.?|inr)?\s*([\d,]+(?:\.\d+)?)",
        "payment_terms": r"(?:terms|payment\s*terms)\s*[:=-]\s*(.+)",
        "bank_last4": r"(?:bank(?:\s*last4|\s*account)?)\s*[:=-]\s*.*?(\d{4})",
        "exception_type": r"(?:exception(?:\s*type)?)\s*[:=-]\s*([A-Z_]+)",
        "exception_detail": r"(?:exception\s*detail|reason|issue)\s*[:=-]\s*(.+)",
    }
    parsed = {}
    for key, pat in patterns.items():
        m = re.search(pat, text, flags=re.I)
        if m:
            parsed[key] = m.group(1).strip()
    if "invoice_amount" not in parsed:
        raise ValueError("Could not find 'Invoice Amount' in uploaded text file.")
    return parsed


def parse_uploaded_invoice(file_bytes, filename, vendors_by_id, seq_num=1):
    """Parse an uploaded .json or .txt invoice file into (invoice_dict, vendor_dict, error)."""
    try:
        text = file_bytes.decode("utf-8", errors="replace").strip()
        if not text:
            return None, None, "Uploaded file is empty."

        if filename.lower().endswith(".json") or text.startswith("{"):
            data = json.loads(text)
            if isinstance(data, dict) and isinstance(data.get("invoice"), dict):
                data = data["invoice"]
            if not isinstance(data, dict):
                return None, None, "JSON must represent a single invoice object."
        else:
            data = _parse_text_invoice(text)

        vendor = resolve_vendor_record(
            vendors_by_id,
            vendor_id=data.get("vendor_id"),
            vendor_name=data.get("vendor_name"),
            category=data.get("vendor_category", "General"),
            contract_terms=data.get("contract_terms") or data.get("payment_terms") or "Net 30",
            bank_on_file_last4=data.get("bank_on_file_last4") or data.get("bank_last4") or "0000",
        )
        invoice = normalize_invoice(data, vendor, seq_num=seq_num)
        return invoice, vendor, None
    except Exception as exc:  # noqa: BLE001
        return None, None, f"Could not parse '{filename}': {exc}"


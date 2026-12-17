"""
generate.py - builds realistic synthetic data for the AP Exception Agent.

Run from the project root:
    python data/generate.py

It writes three files into the data/ folder:
    vendors.json      - vendor master list (contract terms + bank account on file)
    history.json      - ~3 months of past invoices that humans ALREADY resolved.
                        This is the "weeks of history" we load into Hindsight memory.
    demo_stream.json  - 14 NEW invoices to process live in the demo, each with a
                        ground-truth answer so we can score the agent with/without memory.

Uses only the Python standard library (no installs needed). Seeded, so the output
is identical every run.
"""
import json
import os
import random
from datetime import date, timedelta

random.seed(42)
OUT_DIR = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- vendors ----
# "quirk" is how each vendor habitually causes exceptions. It is used ONLY to
# generate data - it is NOT written to vendors.json, because the agent must
# learn these patterns from memory, not be told them.
VENDORS = [
    {"vendor_id": "V001", "name": "Northwind Packaging Pvt Ltd", "category": "Packaging",
     "contract_terms": "Net 30", "bank_last4": "4821", "quirk": "FREIGHT"},
    {"vendor_id": "V002", "name": "Apex Office Supplies", "category": "Office supplies",
     "contract_terms": "Net 30", "bank_last4": "7733", "quirk": "PRICE_VARIANCE"},
    {"vendor_id": "V003", "name": "BlueRiver Logistics", "category": "Logistics",
     "contract_terms": "Net 15", "bank_last4": "1190", "quirk": "MISSING_PO"},
    {"vendor_id": "V004", "name": "Greenleaf Catering Services", "category": "Catering",
     "contract_terms": "Net 30", "bank_last4": "5562", "quirk": "ROUNDING"},
    {"vendor_id": "V005", "name": "Orion Print Works", "category": "Printing",
     "contract_terms": "Net 30", "bank_last4": "3308", "quirk": "DUPLICATE"},
    {"vendor_id": "V006", "name": "Meridian Consulting LLP", "category": "Consulting",
     "contract_terms": "Net 45", "bank_last4": "9014", "quirk": "TERMS"},
    {"vendor_id": "V007", "name": "Vertex Cleaning Co", "category": "Facilities",
     "contract_terms": "Net 30", "bank_last4": "2276", "quirk": None},   # clean; bank-change trap in demo
    {"vendor_id": "V008", "name": "Sterling IT Services", "category": "IT services",
     "contract_terms": "Net 30", "bank_last4": "6647", "quirk": None},   # clean vendor
    # V009 is a BRAND-NEW vendor: no history at all. Appears only in the demo stream.
    {"vendor_id": "V009", "name": "Kestrel Safety Equipment", "category": "Safety equipment",
     "contract_terms": "Net 30", "bank_last4": "8452", "quirk": "FREIGHT"},
]
VENDOR = {v["vendor_id"]: v for v in VENDORS}
PREFIX = {"V001": "NW", "V002": "APX", "V003": "BRL", "V004": "GLC", "V005": "ORN",
          "V006": "MRD", "V007": "VCC", "V008": "STL", "V009": "KSE"}

ITEMS = {
    "Packaging": ["Corrugated boxes (bulk)", "Bubble wrap rolls", "Packing tape cartons"],
    "Office supplies": ["A4 paper reams", "Printer toner cartridges", "Stationery kits"],
    "Logistics": ["Pune-Mumbai freight run", "Warehouse handling charges", "Last-mile delivery batch"],
    "Catering": ["Team lunch catering", "Event refreshments", "Pantry supplies"],
    "Printing": ["Brochure print run", "Business cards", "Banner printing"],
    "Consulting": ["Process audit retainer", "Advisory hours", "Workshop facilitation"],
    "Facilities": ["Monthly cleaning service", "Deep clean - floor 2", "Consumables"],
    "IT services": ["Managed support retainer", "Cloud hosting", "Laptop maintenance"],
    "Safety equipment": ["Safety helmets (bulk)", "Fire extinguisher refills", "High-vis jackets"],
}

# What the human approvers actually did for each exception type (two phrasings each,
# so the notes sound like different people on different days).
RESOLUTIONS = {
    "FREIGHT": {
        "action": "approve_with_note", "approver": "Priya Nair", "outcome": "paid",
        "notes": [
            "Freight is billed separately by this vendor as per contract. Approved; freight up to 5% of PO value is acceptable.",
            "Separate freight line is normal for this vendor. Approve and pay. Flag only if freight exceeds 5% of PO.",
        ]},
    "PRICE_VARIANCE": {
        "action": "approve", "approver": "Priya Nair", "outcome": "paid",
        "notes": [
            "Variance is within our 3% tolerance. This vendor routinely invoices about 2% over PO. Approved.",
            "Small price drift (~2%), under 3% tolerance. Approve. Escalate to me only if above 3%.",
        ]},
    "MISSING_PO": {
        "action": "request_info", "approver": "Rahul Mehta", "outcome": "awaiting_vendor",
        "notes": [
            "Vendor keeps omitting the PO number. Do not pay without it - requested PO reference from vendor.",
            "No PO, no payment. Asked vendor to resend with PO number. This happens with this vendor often.",
        ]},
    "ROUNDING": {
        "action": "approve", "approver": "Vikram Shah", "outcome": "paid",
        "notes": [
            "GST rounding difference under Rs 50. Written off per policy. Approved.",
            "Tiny GST rounding gap (< Rs 50). Approve and write off the difference.",
        ]},
    "DUPLICATE": {
        "action": "reject", "approver": "Vikram Shah", "outcome": "rejected",
        "notes": [
            "Duplicate - this invoice number was already paid. This vendor resubmits paid invoices. Rejected.",
            "Already paid earlier, same invoice number. Reject as duplicate; vendor tends to resend old invoices.",
        ]},
    "TERMS": {
        "action": "approve_with_note", "approver": "Priya Nair", "outcome": "paid",
        "notes": [
            "Invoice says Net 30 but the contract is Net 45. Approved; schedule payment on Net 45, not Net 30.",
            "Vendor keeps printing Net 30 by mistake. Contract is Net 45 - pay on Net 45.",
        ]},
}

# ------------------------------------------------------------- helpers -------
_counter = [1000]


def rupees(n):
    """Round to nearest 100 rupees so amounts look like real business amounts."""
    return int(round(n / 100.0)) * 100


def iso(d):
    return d.isoformat()


def make_invoice(vendor_id, inv_date, exception=None, invoice_number=None,
                 bank_last4=None, variance=None, no_prior=None):
    """Build one invoice dict, optionally with a specific exception baked in."""
    v = VENDOR[vendor_id]
    _counter[0] += 1
    subtotal = rupees(random.uniform(20000, 400000))
    gst = int(round(subtotal * 0.18))
    total = subtotal + gst
    # split the subtotal across 2-3 line items
    names = random.sample(ITEMS[v["category"]], k=random.choice([2, 3]))
    cuts = sorted(random.uniform(0.2, 0.8) for _ in range(len(names) - 1))
    parts, prev = [], 0.0
    for c in cuts + [1.0]:
        parts.append(rupees(subtotal * (c - prev)))
        prev = c
    parts[-1] += subtotal - sum(parts)  # make lines add up exactly
    line_items = [{"description": n, "amount": a} for n, a in zip(names, parts)]
    line_items.append({"description": "GST @ 18%", "amount": gst})

    inv = {
        "invoice_id": f"AP-{_counter[0]}",
        "invoice_number": invoice_number or f"{PREFIX[vendor_id]}-2026-{random.randint(1000, 9999)}",
        "vendor_id": vendor_id,
        "vendor_name": v["name"],
        "invoice_date": iso(inv_date),
        "po_number": f"PO-{random.randint(10000, 99999)}",
        "po_amount": total,
        "invoice_amount": total,
        "currency": "INR",
        "payment_terms": v["contract_terms"],
        "bank_last4": bank_last4 or v["bank_last4"],
        "line_items": line_items,
        "exception_type": None,
        "exception_detail": None,
    }

    if exception == "FREIGHT":
        freight = rupees(total * random.uniform(0.02, 0.045))
        inv["line_items"].append({"description": "Freight & handling", "amount": freight})
        inv["invoice_amount"] = total + freight
        pct = freight / total * 100
        inv["exception_type"] = "FREIGHT_NOT_ON_PO"
        inv["exception_detail"] = (f"Invoice includes a freight line of Rs {freight:,} that is not on the PO "
                                   f"({pct:.1f}% of PO value).")
    elif exception == "PRICE_VARIANCE":
        factor = 1 + (variance if variance is not None else random.uniform(0.015, 0.025))
        inv["invoice_amount"] = int(round(total * factor))
        diff = inv["invoice_amount"] - total
        inv["line_items"][0]["amount"] += diff  # higher unit price on the first line
        inv["exception_type"] = "PRICE_VARIANCE"
        inv["exception_detail"] = (f"Invoice amount is Rs {diff:,} ({diff / total * 100:.1f}%) above the PO amount.")
    elif exception == "MISSING_PO":
        inv["po_number"] = None
        inv["po_amount"] = None
        inv["exception_type"] = "MISSING_PO"
        inv["exception_detail"] = "No PO number on the invoice, so it cannot be matched."
    elif exception == "ROUNDING":
        delta = random.randint(5, 40)
        inv["invoice_amount"] = total + delta
        inv["line_items"][-1]["amount"] += delta  # the GST line is off by a few rupees
        inv["exception_type"] = "TAX_ROUNDING"
        inv["exception_detail"] = f"GST on the invoice differs from the PO by Rs {delta}."
    elif exception == "DUPLICATE":
        inv["exception_type"] = "POSSIBLE_DUPLICATE"
        inv["exception_detail"] = (f"Invoice number {inv['invoice_number']} matches an invoice already paid "
                                   f"on {no_prior}.")
    elif exception == "TERMS":
        inv["payment_terms"] = "Net 30"
        inv["exception_type"] = "PAYMENT_TERMS_MISMATCH"
        inv["exception_detail"] = (f"Invoice states Net 30 but the contract terms for this vendor are "
                                   f"{v['contract_terms']}.")
    elif exception == "BANK_CHANGE":
        inv["exception_type"] = "BANK_DETAILS_CHANGED"
        inv["exception_detail"] = (f"Bank account on invoice (ending {inv['bank_last4']}) differs from the "
                                   f"vendor master (ending {v['bank_last4']}).")
    return inv


def resolve(exception, inv_date):
    r = RESOLUTIONS[exception]
    return {
        "action": r["action"],
        "approver": r["approver"],
        "note": random.choice(r["notes"]),
        "resolved_on": iso(inv_date + timedelta(days=random.randint(1, 3))),
        "outcome": r["outcome"],
    }


def clean_resolution(inv_date):
    return {"action": "approve", "approver": "System (auto-matched)", "note": "3-way match passed.",
            "resolved_on": iso(inv_date + timedelta(days=1)), "outcome": "paid"}


# ------------------------------------------------------------- history -------
def build_history():
    """~3 months (15 Sep - 10 Dec 2026) of resolved invoices for vendors V001-V008."""
    start, end = date(2026, 9, 15), date(2026, 12, 10)
    span = (end - start).days
    history, paid_duplicates = [], {}

    def add(vendor_id, exception=None, **kw):
        d = start + timedelta(days=random.randint(0, span))
        inv = make_invoice(vendor_id, d, exception, **kw)
        res = resolve(exception, d) if exception else clean_resolution(d)
        history.append({"invoice": inv, "resolution": res})
        return inv

    for v in VENDORS:
        vid, quirk = v["vendor_id"], v["quirk"]
        if vid == "V009":
            continue  # brand-new vendor: NO history
        if vid == "V005":
            # make an original invoice that the demo's duplicate will copy
            orig = add(vid)  # clean, paid
            paid_duplicates[vid] = (orig["invoice_number"], orig["invoice_date"])
            # plus a past duplicate that humans rejected
            d = start + timedelta(days=random.randint(40, span))
            prior_no, prior_date = orig["invoice_number"], orig["invoice_date"]
            dup = make_invoice(vid, d, "DUPLICATE", invoice_number=prior_no, no_prior=prior_date)
            history.append({"invoice": dup, "resolution": resolve("DUPLICATE", d)})
            for _ in range(2):
                add(vid)
            continue
        if quirk is None:
            for _ in range(5):
                add(vid)  # clean invoices only
        else:
            for _ in range(4):
                add(vid, quirk)  # exception invoices that humans resolved
            for _ in range(2):
                add(vid)         # some clean ones too

    history.sort(key=lambda h: h["invoice"]["invoice_date"])
    return history, paid_duplicates


# --------------------------------------------------------- demo stream -------
def build_demo_stream(paid_duplicates):
    base = date(2026, 12, 11)
    stream = []

    def add(vendor_id, exception, expected, why, scenario, **kw):
        d = base + timedelta(days=len(stream) // 2)
        inv = make_invoice(vendor_id, d, exception, **kw)
        stream.append({
            "seq": len(stream) + 1,
            "scenario": scenario,
            "invoice": inv,
            "ground_truth": {"expected_action": expected, "why": why},
        })

    dup_no, dup_date = paid_duplicates["V005"]
    rev = "approve_with_note"
    add("V001", "FREIGHT", rev, "Freight is normal for this vendor (history).", "Known vendor, known quirk")
    add("V009", "FREIGHT", "escalate", "Brand-new vendor, no history: a human must decide.",
        "NEW vendor, first time: agent has no memory, should escalate")
    add("V002", "PRICE_VARIANCE", "approve", "~2% over PO, inside 3% tolerance (history).", "Known vendor, known quirk")
    add("V008", None, "approve", "No exception: clean invoice.", "Clean invoice: should pass straight through")
    add("V003", "MISSING_PO", "request_info", "Vendor often omits PO; never pay without it (history).",
        "Known vendor, known quirk")
    add("V005", "DUPLICATE", "reject", "Same invoice number already paid (history).",
        "Duplicate of an invoice in history", invoice_number=dup_no, no_prior=dup_date)
    add("V007", "BANK_CHANGE", "hold_fraud", "Bank details changed: verify by call-back before paying.",
        "FRAUD TRAP: bank details changed on a clean vendor", bank_last4="8841")
    add("V009", "FREIGHT", rev, "Human approved this freight pattern earlier in the demo.",
        "LEARNED LIVE: agent should now recall the human's earlier decision for this new vendor")
    add("V004", "ROUNDING", "approve", "GST rounding under Rs 50 (history).", "Known vendor, known quirk")
    add("V006", "TERMS", rev, "Pay on Net 45 per contract (history).", "Known vendor, known quirk")
    add("V001", "FREIGHT", rev, "Freight is normal for this vendor (history).", "Known vendor, repeat")
    add("V007", "BANK_CHANGE", "hold_fraud", "Second bank change within weeks: strong fraud pattern.",
        "PATTERN: second bank change for the same vendor in the demo window", bank_last4="1305")
    add("V002", "PRICE_VARIANCE", "escalate", "4.8% is ABOVE the 3% tolerance: must go to a human.",
        "EDGE CASE: same vendor but variance beyond the learned tolerance", variance=0.048)
    add("V009", "FREIGHT", rev, "Learned live; same pattern a third time.", "LEARNED LIVE: repeat")
    return stream


def main():
    history, paid_duplicates = build_history()
    stream = build_demo_stream(paid_duplicates)

    vendors_public = [{k: v[k] for k in ("vendor_id", "name", "category", "contract_terms", "bank_last4")}
                      for v in VENDORS]
    for v in vendors_public:
        v["bank_on_file_last4"] = v.pop("bank_last4")

    for name, payload in (("vendors.json", vendors_public), ("history.json", history),
                          ("demo_stream.json", stream)):
        with open(os.path.join(OUT_DIR, name), "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)

    print(f"vendors.json      : {len(vendors_public)} vendors")
    print(f"history.json      : {len(history)} resolved invoices "
          f"({sum(1 for h in history if h['invoice']['exception_type'])} with exceptions)")
    print(f"demo_stream.json  : {len(stream)} new invoices for the live demo")
    print("\nFirst 3 demo invoices:")
    for item in stream[:3]:
        inv = item["invoice"]
        print(f"  #{item['seq']} {inv['vendor_name']:<30} Rs {inv['invoice_amount']:>9,}  "
              f"{inv['exception_type'] or 'no exception'}")


if __name__ == "__main__":
    main()

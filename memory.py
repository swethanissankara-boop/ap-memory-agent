"""
memory.py - everything that talks to Hindsight (the memory layer).

Hindsight has three operations we use:
    retain   -> save a memory            (after a case is resolved)
    recall   -> look memories up         (before deciding a new invoice)
    reflect  -> reason over all memories (pattern / fraud checks, "ask the memory")

One Hindsight "memory bank" = one company's AP memory. seed.py creates a fresh bank
and remembers its name in the file .current_bank, so re-running seed.py = a clean demo reset.
"""
import os

from dotenv import load_dotenv

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(PROJECT_ROOT, ".env"))
BANK_FILE = os.path.join(PROJECT_ROOT, ".current_bank")

BANK_NAME = "Acme AP Exceptions"
BANK_BACKGROUND = (
    "Accounts Payable team of a mid-size Indian company (amounts in INR). This memory holds invoice "
    "exceptions and how human approvers resolved them. Learn each vendor's habits (freight billing, "
    "price drift, missing PO numbers, payment terms, bank accounts), each approver's tolerances, and "
    "the outcome of every decision, including corrections where a human overrode the agent. "
    "Be skeptical about bank-detail changes and duplicate invoices: they are fraud signals."
)


# ------------------------------------------------------------------ setup ---
def get_client():
    """Create the Hindsight client from the .env settings."""
    from hindsight_client import Hindsight

    api_key = os.getenv("HINDSIGHT_API_KEY")
    if not api_key:
        raise RuntimeError("HINDSIGHT_API_KEY is missing. Put it in your .env file.")
    base_url = os.getenv("HINDSIGHT_BASE_URL") or "https://api.hindsight.ai"
    return Hindsight(base_url=base_url, api_key=api_key, timeout=120.0)


def current_bank():
    """Which memory bank is the demo using right now?"""
    if os.path.exists(BANK_FILE):
        name = open(BANK_FILE, encoding="utf-8").read().strip()
        if name:
            return name
    return os.getenv("HINDSIGHT_BANK_ID", "acme-ap-exceptions")


def save_current_bank(bank_id):
    with open(BANK_FILE, "w", encoding="utf-8") as f:
        f.write(bank_id)


def ensure_bank(client, bank_id):
    """Create the memory bank. Tries the richest settings first and degrades gracefully."""
    attempts = [
        dict(bank_id=bank_id, name=BANK_NAME, background=BANK_BACKGROUND,
             disposition={"skepticism": 4, "literalism": 3, "empathy": 2}),
        dict(bank_id=bank_id, name=BANK_NAME, background=BANK_BACKGROUND),
        dict(bank_id=bank_id, name=BANK_NAME),
    ]
    last = None
    for kwargs in attempts:
        try:
            client.create_bank(**kwargs)
            return True
        except Exception as e:  # noqa: BLE001 - the bank may already exist / setting rejected
            last = e
    print(f"[memory] create_bank did not succeed ({last}). Continuing: retain may create it.")
    return False


# ------------------------------------------------- turning invoices to text ---
def describe_invoice(inv):
    """One plain-English paragraph describing an invoice (this is what gets remembered)."""
    po = (f"against PO amount Rs {inv['po_amount']:,}" if inv.get("po_amount")
          else "with NO PO number")
    text = (f"Invoice {inv['invoice_number']} (id {inv['invoice_id']}) from {inv['vendor_name']} "
            f"({inv['vendor_id']}), dated {inv['invoice_date']}, amount Rs {inv['invoice_amount']:,} {po}. "
            f"Payment terms on invoice: {inv['payment_terms']}. "
            f"Bank account on the invoice ends {inv['bank_last4']}.")
    if inv.get("exception_type"):
        text += f" Exception ({inv['exception_type']}): {inv['exception_detail']}"
    else:
        text += " It passed automatic matching with no exception."
    return text


def memory_text(inv, resolution, source="human"):
    """Build the memory sentence for a resolved invoice.

    source: "human"    -> a human approver decided
            "agent"    -> the agent resolved it by itself using precedent
            "override" -> a human CORRECTED the agent (very valuable: teaches it its own mistakes)
    """
    base = describe_invoice(inv)
    who, act = resolution["approver"], resolution["action"]
    when, outcome = resolution.get("resolved_on", ""), resolution.get("outcome", "")
    note = resolution.get("note", "")
    if source == "agent":
        tail = (f" The AP agent resolved this by itself using past precedent: action {act}. "
                f"Reasoning: {note}")
    elif source == "override":
        prev = resolution.get("agent_action", "?")
        tail = (f" CORRECTION: the AP agent proposed '{prev}' but {who} overrode it to '{act}'. "
                f"The agent was wrong here. Note: {note}")
    else:
        tail = (f" Resolution by {who}: action {act}, outcome {outcome}"
                f"{', resolved on ' + when if when else ''}. Approver note: {note}")
    return base + tail


# ------------------------------------------------------------------ retain ---
def retain(client, bank_id, content, context="ap_invoice_resolution"):
    client.retain(bank_id=bank_id, content=content, context=context)


def retain_many(client, bank_id, texts, context="ap_invoice_resolution", batch_size=10):
    """Retain a list of memories. Uses retain_batch; falls back to one-by-one if it fails."""
    done = 0
    for i in range(0, len(texts), batch_size):
        chunk = texts[i:i + batch_size]
        try:
            client.retain_batch(bank_id=bank_id,
                                items=[{"content": t, "context": context} for t in chunk])
        except Exception as e:  # noqa: BLE001
            print(f"[memory] retain_batch failed ({e}); falling back to single retains")
            for t in chunk:
                retain(client, bank_id, t, context)
        done += len(chunk)
        print(f"[memory] retained {done}/{len(texts)}")


# ------------------------------------------------------------------ recall ---
def _query_vendor(inv):
    return (f"Vendor: {inv['vendor_name']}. History of invoices, bank account, payment terms and "
            f"how exceptions from this vendor were resolved.")


def _query_exception(inv):
    return (f"Vendor: {inv['vendor_name']}. Exception {inv.get('exception_type')}: "
            f"{inv.get('exception_detail')} How did approvers resolve this kind of exception, "
            f"and what limits did they approve?")


def recall_for_invoice(client, bank_id, inv, max_memories=10):
    """Recall what we know that is relevant to this invoice. Returns a list of {type, text}."""
    seen, out = set(), []
    for q in (_query_vendor(inv), _query_exception(inv)):
        result = client.recall(bank_id=bank_id, query=q, budget="mid")
        for r in getattr(result, "results", []) or []:
            text = getattr(r, "text", None) or str(r)
            if text not in seen:
                seen.add(text)
                out.append({"type": getattr(r, "type", "memory"), "text": text})
    return out[:max_memories]


# ----------------------------------------------------------------- reflect ---
def reflect(client, bank_id, question):
    """Ask Hindsight to reason across ALL memories (patterns, trends). Returns text."""
    resp = client.reflect(bank_id=bank_id, query=question)
    return getattr(resp, "text", None) or str(resp)

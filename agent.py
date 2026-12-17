"""
agent.py - the AP Exception Agent: recall -> decide -> (guardrails) -> retain.

For every invoice that fails automatic matching the agent:
  1. RECALLS relevant memories from Hindsight (vendor history, past resolutions, approver limits)
  2. asks the LLM (Groq) to decide, using ONLY that precedent
  3. applies hard safety guardrails in code
  4. the caller then RETAINS the outcome so the agent is smarter next time

Memory can be switched OFF (use_memory=False) to show the generic "before" behaviour.
"""
import json
import os
import re
import time

from dotenv import load_dotenv

import memory

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

PRIMARY_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
FALLBACK_MODEL = os.getenv("GROQ_FALLBACK_MODEL", "qwen/qwen3-32b")

ACTIONS = {"approve", "approve_with_note", "request_info", "reject", "hold_fraud", "escalate"}
PAYS_MONEY = {"approve", "approve_with_note"}   # never allowed without precedent
CONFIDENCE_FLOOR = 0.7

# Used by the "scripted human" demo helper and the offline test.
DEMO_APPROVERS = {"approve": "Priya Nair", "approve_with_note": "Priya Nair",
                  "request_info": "Rahul Mehta", "reject": "Vikram Shah",
                  "hold_fraud": "Anjali Rao", "escalate": "Priya Nair"}

SYSTEM_PROMPT = """You are an Accounts Payable exception-handling agent for a mid-size company (amounts in INR).
You get ONE invoice that failed automatic 3-way matching, the vendor master record, and MEMORIES retrieved
from the company's AP memory (past exceptions and exactly how human approvers resolved them).

Choose exactly one action:
- approve            : pay as invoiced
- approve_with_note  : pay, with an instruction (e.g. pay on contract terms)
- request_info       : do not pay yet; ask the vendor for missing information
- reject             : reject the invoice (e.g. duplicate)
- hold_fraud         : stop payment and verify (suspected fraud)
- escalate           : send to a human approver

Rules (follow strictly):
1. Decide ONLY from precedent in the MEMORIES. Never invent precedent. Memories about OTHER vendors do not count
   as precedent for this vendor.
2. Auto-resolve only if the memories show a human resolved the same kind of exception for this vendor AND this
   invoice stays within any limit those humans approved (e.g. a tolerance percentage). If the invoice goes beyond an
   approved limit, or there is no relevant precedent, the action MUST be "escalate".
3. If the bank account on the invoice differs from the vendor master, the action MUST be "hold_fraud". If memories
   show earlier bank-detail changes for this vendor, say so: it is a pattern.
4. If the invoice number was already paid and this vendor has a history of resubmitting, "reject" is appropriate.
5. Corrections in memory (where a human overrode the agent) outweigh older decisions.
6. Cite memories by their tag like [M2] in your reasoning. Keep reasoning to 2-3 sentences.

Reply with ONLY a JSON object, no other text:
{"action": "<one of the actions>", "confidence": <0.0-1.0>, "reasoning": "<2-3 sentences citing [M#]>",
 "memories_used": [<numbers of the memories you relied on>], "suggested_note": "<short note for the AP record>"}"""


# ------------------------------------------------------------------- LLM ---
def groq_llm(system, user, model):
    """Call Groq. Returns the raw text of the reply."""
    from groq import Groq

    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is missing. Put it in your .env file.")
    client = Groq(api_key=api_key)
    kwargs = dict(model=model, temperature=0, max_completion_tokens=2500,
                  messages=[{"role": "system", "content": system},
                            {"role": "user", "content": user}])
    try:
        resp = client.chat.completions.create(response_format={"type": "json_object"}, **kwargs)
    except Exception as e:  # noqa: BLE001
        if "response_format" in str(e).lower() or "json" in str(e).lower():
            resp = client.chat.completions.create(**kwargs)   # model doesn't support JSON mode
        else:
            raise
    return resp.choices[0].message.content or ""


def extract_json(text):
    """Pull the JSON object out of a model reply (handles <think> blocks and code fences)."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    text = re.sub(r"```(?:json)?", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in reply")
    return json.loads(text[start:end + 1])


def validate(d):
    action = str(d.get("action", "")).strip().lower()
    if action not in ACTIONS:
        raise ValueError(f"bad action: {action!r}")
    try:
        conf = float(d.get("confidence", 0.5))
    except (TypeError, ValueError):
        conf = 0.5
    raw_used = d.get("memories_used")
    used = []
    if isinstance(raw_used, list):
        for n in raw_used:
            try:
                used.append(int(str(n).strip("[]M ")))
            except ValueError:
                pass
    return {"action": action, "confidence": max(0.0, min(1.0, conf)),
            "reasoning": str(d.get("reasoning", "")).strip(),
            "memories_used": used, "suggested_note": str(d.get("suggested_note", "")).strip()}


def ask_llm(system, user, llm=groq_llm, models=None, tries=2):
    """Call the LLM until we get a valid decision. Retries, then falls back to a second model."""
    models = models or [PRIMARY_MODEL, FALLBACK_MODEL]
    last = None
    for model in models:
        for attempt in range(tries):
            try:
                return validate(extract_json(llm(system, user, model)))
            except Exception as e:  # noqa: BLE001 - JSON errors, API errors, rate limits...
                last = e
                time.sleep(1.0 * (attempt + 1))
    raise RuntimeError(f"LLM failed after retries: {last}")


# --------------------------------------------------------------- prompts ---
def build_user_prompt(invoice, vendor, memories, use_memory):
    inv = {k: v for k, v in invoice.items()}
    if not use_memory:
        mem = "(memory is switched OFF - you have no company history at all)"
    elif not memories:
        mem = "(no relevant memories found)"
    else:
        mem = "\n".join(f"[M{i}] ({m['type']}) {m['text']}" for i, m in enumerate(memories, 1))
    return (f"INVOICE:\n{json.dumps(inv, indent=1, ensure_ascii=False)}\n\n"
            f"VENDOR MASTER RECORD:\n{json.dumps(vendor, indent=1, ensure_ascii=False)}\n\n"
            f"MEMORIES:\n{mem}")


# ------------------------------------------------------------ guardrails ---
def apply_guardrails(invoice, d, memories):
    """Hard safety rules enforced in code, whatever the LLM says. Returns (decision, notes)."""
    notes = []
    action = d["action"]
    if invoice.get("exception_type") == "BANK_DETAILS_CHANGED" and action != "hold_fraud":
        notes.append(f"Guardrail: bank details changed, forced '{action}' -> 'hold_fraud'.")
        action = "hold_fraud"
    if action in PAYS_MONEY and not memories:
        notes.append(f"Guardrail: no precedent in memory, never pay without it: '{action}' -> 'escalate'.")
        action = "escalate"
    if action != "escalate" and action != "hold_fraud" and d["confidence"] < CONFIDENCE_FLOOR:
        notes.append(f"Guardrail: confidence {d['confidence']:.2f} < {CONFIDENCE_FLOOR}: '{action}' -> 'escalate'.")
        action = "escalate"
    d = dict(d, action=action)
    return d, notes


# ------------------------------------------------------------- main entry ---
def process_invoice(invoice, vendor, client, bank_id, use_memory=True, llm=groq_llm, models=None):
    """Decide one invoice. Returns a dict the UI can show. Does NOT retain (the caller does)."""
    if not invoice.get("exception_type"):
        return {"action": "approve", "confidence": 1.0, "source": "rule", "memories": [],
                "memories_used": [], "guardrails": [], "suggested_note": "3-way match passed.",
                "reasoning": "No exception: the invoice passed automatic matching, so it goes straight to payment."}

    memories = []
    recall_failed = False
    if use_memory:
        try:
            memories = memory.recall_for_invoice(client, bank_id, invoice)
        except Exception as e:  # noqa: BLE001 - never crash on memory service error
            print(f"[agent] recall failed: {e}")
            recall_failed = True
        if not recall_failed and invoice["exception_type"] in ("BANK_DETAILS_CHANGED", "POSSIBLE_DUPLICATE"):
            # high-risk cases: also ask Hindsight to reason over ALL memories for a pattern
            try:
                pattern = memory.reflect(
                    client, bank_id,
                    f"Has {invoice['vendor_name']} had bank-detail changes, duplicate invoices or other "
                    f"suspicious activity before? Summarise briefly with dates.")
                memories.append({"type": "reflection", "text": f"Pattern analysis: {pattern}"})
            except Exception as e:  # noqa: BLE001 - reflection is a bonus, never block on it
                print(f"[agent] reflect failed: {e}")

    prompt = build_user_prompt(invoice, vendor, memories, use_memory)
    try:
        d = ask_llm(SYSTEM_PROMPT, prompt, llm=llm, models=models)
        source = "llm"
    except Exception as e:  # noqa: BLE001
        d = {"action": "escalate", "confidence": 0.0, "memories_used": [], "suggested_note": "",
             "reasoning": f"The LLM could not produce a valid answer ({e}). Escalating to a human to be safe."}
        source = "error"

    d, notes = apply_guardrails(invoice, d, memories)
    d.update(source=source, memories=memories, guardrails=notes)
    return d


# -------------------------------------------------- scoring & demo helpers ---
def score(decision, item):
    """Compare the agent's action with the ground truth for a demo-stream item."""
    expected = item["ground_truth"]["expected_action"]
    return {"expected": expected, "agent_action": decision["action"],
            "correct": decision["action"] == expected, "auto": decision["action"] != "escalate"}


def scripted_human(item):
    """DEMO HELPER: the answer a human approver would give (from the data's ground truth)."""
    gt = item["ground_truth"]
    inv = item["invoice"]
    if gt["expected_action"] != "escalate":
        action, note = gt["expected_action"], gt["why"]
    elif inv["exception_type"] == "PRICE_VARIANCE":
        action = "request_info"
        note = ("Variance is above our 3% tolerance. Do not approve: query the price increase with the "
                "vendor first. The 3% tolerance still stands for smaller drifts.")
    else:  # first-time vendor with a freight line
        action = "approve_with_note"
        note = ("Confirmed with the vendor contract: this vendor bills freight separately. Approved; "
                "freight up to 5% of PO value is acceptable for this vendor.")
    return {"action": action, "approver": DEMO_APPROVERS[action], "note": note,
            "outcome": "paid" if action in PAYS_MONEY else "pending", "resolved_on": inv["invoice_date"]}


def retain_agent_decision(client, bank_id, invoice, decision):
    res = {"action": decision["action"], "approver": "AP Agent", "note": decision["reasoning"],
           "resolved_on": invoice["invoice_date"], "outcome": "auto-resolved"}
    memory.retain(client, bank_id, memory.memory_text(invoice, res, "agent"))


def retain_human_decision(client, bank_id, invoice, human, agent_action=None):
    """Save a human's resolution. If it contradicts what the agent proposed, save it as a CORRECTION."""
    if agent_action and agent_action not in ("escalate", human["action"]):
        human = dict(human, agent_action=agent_action)
        memory.retain(client, bank_id, memory.memory_text(invoice, human, "override"))
    else:
        memory.retain(client, bank_id, memory.memory_text(invoice, human, "human"))

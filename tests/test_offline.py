"""
test_offline.py - tests the whole pipeline WITHOUT internet, using stand-ins:
  FakeHindsight : stores memories in a list; recall returns those mentioning the vendor
  fake_llm      : a tiny rule-based "LLM" that reads the memories in the prompt
This checks our plumbing (seeding, recall, JSON parsing, guardrails, retain-after-human, scoring).
It does NOT test the real Hindsight or the real Groq model: run check_setup.py for that.

Run:  python tests/test_offline.py
"""
import asyncio
from datetime import datetime, timezone
import json
import os
import re
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    import dotenv  # noqa: F401
except ImportError:  # allow running without python-dotenv installed
    sys.modules["dotenv"] = types.SimpleNamespace(load_dotenv=lambda *a, **k: None)

import agent  # noqa: E402
import band_agent  # noqa: E402
import invoice_helpers as ih  # noqa: E402
import memory  # noqa: E402


class FakeHindsight:
    def __init__(self):
        self.store = []

    def create_bank(self, **kw):
        pass

    def retain(self, bank_id, content, **kw):
        self.store.append(content)

    def retain_batch(self, bank_id, items, **kw):
        self.store += [i["content"] for i in items]

    def recall(self, bank_id, query, **kw):
        m = re.search(r"Vendor: (.*?)\.", query)
        vendor = m.group(1) if m else ""
        hits = [types.SimpleNamespace(type="experience", text=t) for t in self.store if vendor and vendor in t]
        return types.SimpleNamespace(results=hits)

    def reflect(self, bank_id, query, **kw):
        return types.SimpleNamespace(text="Fake reflection: " + str(len(self.store)) + " memories")


def fake_llm(system, user, model):
    """Rule-based stand-in: auto-resolve only with same-vendor precedent of the same exception type."""
    inv = json.loads(re.search(r"INVOICE:\n(.*?)\n\nVENDOR", user, re.S).group(1))
    mems = re.findall(r"\[M(\d+)\] \(.*?\) (.*)", user)
    exc = inv["exception_type"]
    same = [(n, t) for n, t in mems if f"Exception ({exc})" in t and inv["vendor_name"] in t and "CORRECTION" not in t]
    if exc == "PRICE_VARIANCE":
        pct = float(re.search(r"\(([\d.]+)%\)", inv["exception_detail"]).group(1))
        if pct > 3:
            return json.dumps({"action": "escalate", "confidence": 0.9, "reasoning": "above tolerance [M1]",
                               "memories_used": [1], "suggested_note": ""})
    if not same:
        return "```json\n" + json.dumps({"action": "escalate", "confidence": 0.9, "reasoning": "no precedent",
                                         "memories_used": [], "suggested_note": ""}) + "\n```"
    n, t = same[0]
    act = re.search(r"action (\w+)", t).group(1)
    return "<think>hmm {not json}</think>" + json.dumps({"action": act, "confidence": 0.9,
            "reasoning": f"Precedent [M{n}]", "memories_used": [int(n)], "suggested_note": ""})


def main():
    vendors = {v["vendor_id"]: v for v in json.load(open(os.path.join(ROOT, "data", "vendors.json")))}
    stream = json.load(open(os.path.join(ROOT, "data", "demo_stream.json")))
    history = json.load(open(os.path.join(ROOT, "data", "history.json")))

    def run(use_memory):
        client, bank = FakeHindsight(), "test"
        if use_memory:
            memory.retain_many(client, bank, [memory.memory_text(h["invoice"], h["resolution"]) for h in history])
        res = []
        for item in stream:
            inv = item["invoice"]
            dec = agent.process_invoice(inv, vendors[inv["vendor_id"]], client, bank, use_memory,
                                        llm=fake_llm, models=["m"])
            if use_memory and dec["action"] != "escalate":
                agent.retain_agent_decision(client, bank, inv, dec)
            if use_memory and dec["action"] == "escalate":
                agent.retain_human_decision(client, bank, inv, agent.scripted_human(item), "escalate")
            res.append((item, dec, agent.score(dec, item)))
        return res

    off, on = run(False), run(True)
    for name, r in (("OFF", off), ("ON", on)):
        auto = sum(s["auto"] for _, _, s in r)
        ok = sum(s["correct"] for _, _, s in r)
        print(f"memory {name:<3}: auto-resolved {auto}/14, correct {ok}/14")
    print()
    for (item, dec, s) in on:
        flag = "ok " if s["correct"] else "BAD"
        print(f"  {flag} #{item['seq']:>2} expected={s['expected']:<17} got={dec['action']:<17} {dec['guardrails']}")

    # --- assertions on the behaviours that matter ---
    assert sum(s["correct"] for _, _, s in on) > sum(s["correct"] for _, _, s in off), "memory must help"
    on_by = {i["seq"]: d for i, d, _ in on}
    assert on_by[2]["action"] == "escalate", "new vendor first time must escalate"
    assert on_by[8]["action"] == "approve_with_note", "must have learned the new vendor live"
    assert on_by[7]["action"] == "hold_fraud" and on_by[12]["action"] == "hold_fraud"
    assert on_by[13]["action"] == "escalate", "variance above tolerance must escalate"
    off_by = {i["seq"]: d for i, d, _ in off}
    assert off_by[7]["action"] == "hold_fraud", "bank-change guardrail works with memory OFF"
    assert agent.extract_json('<think>{x}</think>```json\n{"a": 1}\n```') == {"a": 1}
    # guardrail: LLM says approve with no memories -> must be escalated
    d, notes = agent.apply_guardrails({"exception_type": "FREIGHT_NOT_ON_PO"},
                                      {"action": "approve", "confidence": 0.99}, [])
    assert d["action"] == "escalate" and notes
    # LLM garbage -> safe escalate
    bad = agent.process_invoice(stream[0]["invoice"], vendors["V001"], FakeHindsight(), "t", True,
                                llm=lambda s, u, m: "not json at all", models=["m"])
    assert bad["action"] == "escalate" and bad["source"] == "error"

    # --- custom / uploaded invoice checks ---
    sample_bytes = json.dumps(ih.SAMPLE_UPLOAD_TEMPLATE).encode("utf-8")
    c_inv, c_vend, err = ih.parse_uploaded_invoice(sample_bytes, "sample_invoice.json", vendors, seq_num=1)
    assert err is None and c_vend["vendor_id"] == "V001" and c_inv["exception_type"] == "FREIGHT_NOT_ON_PO"

    txt_payload = (
        "Vendor: Horizon Custom Tech\n"
        "Invoice Number: HCT-2026-01\n"
        "Invoice Amount: Rs 85,000\n"
        "PO Amount: Rs 82,000\n"
        "Bank Last4: 5511\n"
        "Exception Type: FREIGHT_NOT_ON_PO\n"
        "Exception Detail: Freight Rs 3,000 not on PO\n"
    ).encode("utf-8")
    t_inv, t_vend, err = ih.parse_uploaded_invoice(txt_payload, "bill.txt", vendors, seq_num=2)
    assert err is None and t_vend["name"] == "Horizon Custom Tech" and t_inv["invoice_amount"] == 85000

    # auto-detect bank mismatch even if exception_type wasn't manually set
    mismatch_inv = ih.normalize_invoice(
        {"invoice_amount": 50000, "bank_last4": "9999", "exception_type": "None (Clean 3-way match)"},
        vendors["V007"],
        seq_num=3,
    )
    assert mismatch_inv["exception_type"] == "BANK_DETAILS_CHANGED"
    mismatch_dec = agent.process_invoice(mismatch_inv, vendors["V007"], FakeHindsight(), "t", False,
                                         llm=fake_llm, models=["m"])
    assert mismatch_dec["action"] == "hold_fraud"

    # --- Band SDK room adapter checks ---
    class FakeBandTools:
        agent_id = "agent-self"
        participants = [{"id": "human-1", "handle": "swethanissankara", "name": "Priya"}]

        def __init__(self):
            self.sent = []
            self.mentions_used = []
            self.no_replies = []

        def available_mention_handles(self):
            return ["swethanissankara"]

        async def send_message(self, content, mentions=None, *, attachment_ids=None):
            assert mentions and len(mentions) >= 1, "Band requires at least one mention"
            self.sent.append(content)
            self.mentions_used.append(mentions)

        async def no_reply(self, reason=None):
            self.no_replies.append(reason)

    band_mem = FakeHindsight()
    memory.retain_many(band_mem, "band-test", [memory.memory_text(h["invoice"], h["resolution"]) for h in history])
    adapter = band_agent.APBandAdapter(
        hindsight_client=band_mem,
        bank_id="band-test",
        llm=fake_llm,
        vendors=vendors,
        stream={it["seq"]: it for it in stream},
    )
    tools = FakeBandTools()

    def make_msg(content, sender="human-1"):
        return band_agent.PlatformMessage(
            id="m1",
            room_id="room-1",
            content=content,
            sender_id=sender,
            sender_type="User",
            sender_name="Priya",
            message_type="text",
            metadata={},
            created_at=datetime.now(timezone.utc),
        )

    async def run_band_checks():
        assert band_agent.strip_mentions("@[[123e4567-e89b]] check #2") == "check #2"
        assert band_agent.strip_mentions("@AP Exception Agent check #2") == "check #2"
        await adapter.on_message(make_msg("@swethanissankara/ap-agent check #2"), tools, [], None, None,
                                 is_session_bootstrap=False, room_id="room-1")
        assert "`escalate`" in tools.sent[-1], "Band room #2 must escalate"

        await adapter.on_message(
            make_msg("@ap-agent teach approve_with_note Freight up to 5% is acceptable"),
            tools, [], None, None, is_session_bootstrap=False, room_id="room-1",
        )
        assert "Saved **human resolution**" in tools.sent[-1]

        await adapter.on_message(make_msg("@ap-agent check #8"), tools, [], None, None,
                                 is_session_bootstrap=False, room_id="room-1")
        assert "`approve_with_note`" in tools.sent[-1], "Band room #8 must auto-resolve after teaching #2"

        await adapter.on_message(make_msg("@ap-agent ask Which vendors changed bank details?"), tools, [], None, None,
                                 is_session_bootstrap=False, room_id="room-1")
        assert "Fake reflection:" in tools.sent[-1]

        await adapter.on_message(make_msg("self echo", sender="agent-self"), tools, [], None, None,
                                 is_session_bootstrap=False, room_id="room-1")
        assert len(tools.no_replies) == 1

    asyncio.run(run_band_checks())

    # --- error / function-calling resilience checks ---
    # 1. recall outage -> safe escalate (no payment without precedent)
    broken_mem = FakeHindsight()
    broken_mem.recall = lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("Hindsight timeout"))
    err_dec = agent.process_invoice(stream[0]["invoice"], vendors["V001"], broken_mem, "t", True,
                                    llm=lambda s, u, m: json.dumps({"action": "approve", "confidence": 0.99,
                                                                    "reasoning": "ok", "memories_used": "M12"}),
                                    models=["m"])
    assert err_dec["action"] == "escalate" and err_dec["memories_used"] == []

    print("\nALL OFFLINE CHECKS PASSED")


if __name__ == "__main__":
    agent.time.sleep = lambda s: None  # don't wait during the retry test
    main()

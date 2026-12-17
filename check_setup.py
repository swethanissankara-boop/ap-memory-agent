"""
check_setup.py - run this FIRST to confirm your keys work.

    python check_setup.py

It tests (1) Groq answers, (2) Hindsight can retain + recall a test memory.
If something fails, copy the error text (NOT your keys) and send it to Claude.
"""
import time

import agent
import memory


def check_groq():
    print("1) Testing Groq ...")
    text = agent.groq_llm("Reply with only JSON.", 'Reply with exactly {"ok": true}', agent.PRIMARY_MODEL)
    print("   Groq replied:", text.strip()[:120])


def check_hindsight():
    print("2) Testing Hindsight ...")
    client = memory.get_client()
    bank = f"setup-check-{int(time.time())}"
    memory.ensure_bank(client, bank)
    memory.retain(client, bank, "Test vendor Acme Tools always bills freight separately. Priya approved it.")
    print("   retained a test memory. Waiting a few seconds, then recalling ...")
    time.sleep(8)
    res = client.recall(bank_id=bank, query="How does Acme Tools bill freight?")
    items = getattr(res, "results", []) or []
    print(f"   recalled {len(items)} memories")
    for r in items[:3]:
        print("   -", getattr(r, "text", r))


if __name__ == "__main__":
    for fn in (check_groq, check_hindsight):
        try:
            fn()
            print("   OK\n")
        except Exception as e:  # noqa: BLE001
            print(f"   FAILED: {type(e).__name__}: {e}\n")

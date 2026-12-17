"""
seed.py - loads the 3 months of past invoice decisions (data/history.json) into Hindsight.

    python seed.py            -> creates a FRESH memory bank and seeds it   (also = demo reset)
    python seed.py --bank X   -> use / create the bank named X

The bank name is saved in .current_bank so the app uses it automatically.
Run this once before the demo, and again whenever you want a clean slate.
"""
import argparse
import json
import os
import time

import memory

ROOT = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bank", default=None, help="bank id (default: new timestamped bank)")
    args = ap.parse_args()

    bank_id = args.bank or f"acme-ap-{time.strftime('%Y%m%d-%H%M%S')}"
    with open(os.path.join(ROOT, "data", "history.json"), encoding="utf-8") as f:
        history = json.load(f)

    client = memory.get_client()
    print(f"Creating bank '{bank_id}' ...")
    memory.ensure_bank(client, bank_id)

    texts = [memory.memory_text(h["invoice"], h["resolution"], "human") for h in history]
    print(f"Seeding {len(texts)} past invoice decisions (this can take a minute or two) ...")
    memory.retain_many(client, bank_id, texts)

    memory.save_current_bank(bank_id)
    print(f"\nDone. The app will now use bank '{bank_id}'.")


if __name__ == "__main__":
    main()

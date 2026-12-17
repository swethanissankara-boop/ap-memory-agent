# AP Exception Agent: an invoice agent that learns, powered by Hindsight memory & Band AI

Accounts-payable teams lose hours on the same invoice exceptions again and again: a vendor that always bills
freight separately, one that drifts 2% over the PO, one that keeps omitting PO numbers. Senior staff resolve
the same cases repeatedly because nothing remembers.

This agent **remembers every exception and exactly how humans resolved it**, using
[Hindsight](https://hindsight.vectorize.io/) as its memory layer, [Groq](https://groq.com/) for reasoning,
a **Streamlit** landing + interactive workbench UI, and **[Band AI](https://www.band.ai/)** (`band-sdk`)
so humans and peer agents can collaborate with `@AP Exception Agent` directly inside a Band Room.

<img width="1127" height="611" alt="image" src="https://github.com/user-attachments/assets/6cf87968-9987-4385-9044-4430ec37c3ef" />

## How Hindsight memory is used (the core of the project)

| Hindsight operation | Where | What for |
|---|---|---|
| **retain** | `memory.py`, `agent.py` | After every resolved invoice we save the case: vendor, exception, amount, bank account, approver, decision, outcome and the approver's note. We save three kinds of memory: **human** decisions, **agent** auto-resolutions, and **overrides**, where a human corrects the agent (so it learns from its own mistakes). |
| **recall** | `memory.recall_for_invoice` | Before every decision we recall (a) the vendor's history and (b) how similar exceptions were resolved, including any tolerance limits approvers accepted (e.g. "up to 3%"). |
| **reflect** | `memory.reflect` | For fraud-sensitive cases (bank-detail changes, duplicates) it reasons across **all** memories to detect patterns ("this vendor changed bank details twice in a month"). Also available in the **Memory & Audit Log** tab and via `@ap-agent ask ...` in Band Rooms. |
| **memory bank** | `memory.ensure_bank` | One bank per company, with a background describing the AP domain and a skeptical disposition for fraud. |

## What's included in the prototype

1. **Scrollable Product Landing + Live Workbench (`styles.py`, `app.py`)**
   - Opens with a concise overview page explaining the problem, the 3-step `Recall → Decide → Retain` loop, and a **Launch Live Workbench →** CTA button at the bottom.
   - **Invoice Queue (14):** Memory ON/OFF toggle + side-by-side scoreboard comparing stateless baseline vs. memory-enabled resolution.
   - **Custom / Upload Invoice (`invoice_helpers.py`):** Upload `.json` or `Key: Value` `.txt` invoices (with a downloadable sample template), or build custom invoices for existing or brand-new vendors using quick presets, with automatic bank-mismatch detection.
   - **Memory & Audit Log:** Live session audit timeline tracking every decision, confidence, guardrail trigger, human resolution, and override, plus **Ask the Memory** (`reflect`) and Band Room connection status.

2. **Band AI Desktop Room Integration (`band_agent.py`, `band-sdk`)**
   - Connects the AP Exception Agent as a remote agent seat in Band Desktop / `app.band.ai` sharing the same Hindsight memory bank.
   - Supports `@mention` commands in a Band Room:
     - `check #2` (or `#1`–`#14`) — process a demo invoice
     - `process {json}` or `Vendor: ..., Invoice Amount: ...` — evaluate a custom invoice
     - `teach <action> <note>` — teach the agent after an escalation
     - `override <action> <note>` — save a human correction (`override` memory)
     - `ask <question>` — query Hindsight `reflect` across all memories

## Safety guardrails (in code, not just in the prompt)
- Bank details changed: always `hold_fraud`, whatever the LLM says (also auto-detected on custom invoices).
- Never approve a payment without precedent in memory: forced to `escalate`.
- Low confidence (`< 0.7`) means escalate.
- Hindsight `recall` / `reflect` / `retain` failures never crash the agent: payments safely escalate and Band Room turns still reply cleanly.
- If the LLM returns invalid JSON or errors, the call is retried, then a fallback model is used, then the case is escalated.

## Setup & Verification (for anyone cloning this repo)

1. **Create a virtual environment & install dependencies**
   ```bash
   python -m venv venv
   venv\Scripts\activate            # Mac/Linux: source venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Quick Offline Verification (NO API keys required)**
   ```bash
   python tests/test_offline.py
   ```
   Verifies the full pipeline end-to-end using stand-ins (`FakeHindsight` + `fake_llm`): Memory OFF vs. Memory ON scoring, live learning on a new vendor, bank-change fraud guardrails, custom JSON/TXT invoice parsing, Band `@mention` adapter turns, and error/timeout fallbacks.

3. **Full Live Setup (Groq + Hindsight + Band AI)**
   Copy `.env.example` to `.env` and fill in your `GROQ_API_KEY` and `HINDSIGHT_API_KEY`:
   ```bash
   copy .env.example .env           # Mac/Linux: cp .env.example .env
   ```
   For Band AI Desktop, copy `agent_config.example.yaml` to `agent_config.yaml` and add your Band `agent_id` and `api_key` (or set `BAND_AGENT_ID` and `BAND_API_KEY` in `.env`).

   Then verify live keys and seed a fresh Hindsight memory bank:
   ```bash
   python check_setup.py            # verifies live Groq + Hindsight connectivity
   python seed.py                   # creates a fresh memory bank and loads 3 months of history
   ```
   *(Optional: `python data/generate.py` regenerates the synthetic `data/` files deterministically.)*

4. **Launch the Prototype**
   - **Terminal 1 (Web UI — Landing Page + Workbench):**
     ```bash
     streamlit run app.py
     ```
   - **Terminal 2 (Band AI Room listener):**
     ```bash
     python band_agent.py
     ```
<img width="1612" height="723" alt="image" src="https://github.com/user-attachments/assets/4a0db225-ce8b-47cb-b385-4ec88a89b9ea" />

## Demo script (about 3 minutes)
1. Start on the **Landing Page**, walk through the 3-step loop briefly, and click **Launch Live Workbench →**.
2. Click **Baseline: all 14 with memory OFF**: the generic agent escalates almost everything.
3. Switch Memory ON, invoice **#1** (Northwind): recalls that this vendor bills freight separately and approves.
4. Invoice **#2** (Kestrel, brand-new vendor): no history, so it escalates. Teach it as the human (in the UI or via `@AP Exception Agent teach approve_with_note ...` in your Band Room).
5. Invoices **#8** and **#14** (Kestrel again): it now handles it alone, **learned live**.
6. Invoices **#7** and **#12** (Vertex): bank details changed. Holds payment and detects the repeat pattern.
7. Invoice **#13** (Apex 4.8% over): exceeds the learned 3% limit, so it escalates.
8. Show **Custom / Upload Invoice** (upload a `.json`/`.txt` or run a preset), then show the **Memory & Audit Log** scoreboard and **Ask the memory**.

<img width="1915" height="901" alt="image" src="https://github.com/user-attachments/assets/44da4303-ef0f-4518-a192-59d0563cc84b" />

## Files
- `agent.py` — decision logic, JSON validation, retries, fallback model, and code guardrails
- `memory.py` — Hindsight memory layer (`ensure_bank`, `retain`, `recall_for_invoice`, `reflect`)
- `app.py` — Streamlit landing router, 14-invoice queue, custom/upload tab, and audit log
- `styles.py` — custom CSS and scrollable landing page
- `invoice_helpers.py` — custom/uploaded `.json` & `.txt` parser, presets, and vendor/bank checks
- `band_agent.py` — Band AI Room `SimpleAdapter` agent (`@mention` command handler)
- `.env.example` — template for API keys (`GROQ_API_KEY`, `HINDSIGHT_API_KEY`, optional Band vars)
- `agent_config.example.yaml` — template for Band agent credentials (`agent_config.yaml`)
- `seed.py` — loads 3 months of synthetic history into a fresh Hindsight bank
- `check_setup.py` — live Groq + Hindsight connectivity check
- `data/generate.py` — synthetic vendors, history, and 14-invoice demo stream generator
- `tests/test_offline.py` — offline end-to-end tests (queue, custom upload, error resilience, Band adapter)

Data is fully synthetic.

## Conclusion
Static rules and stateless prompts fail on real Accounts Payable exceptions because vendor habits, tolerance limits, and human corrections change over time. By combining Hindsight episodic memory (retain, recall, reflect, and first-class override corrections) with deterministic Python guardrails and real-time Band AI room collaboration, this agent turns repetitive manual escalations into auditable, precedent-backed decisions improving auto-resolution from 3/14 to 12/14 and decision accuracy from 5/14 to 14/14 while keeping strict fraud and safety locks in code.

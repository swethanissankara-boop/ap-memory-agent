"""
app.py - AP Exception Agent: scrollable landing page + interactive Hindsight workbench.

Run:  streamlit run app.py
"""
from datetime import date, datetime
import json
import os

import streamlit as st

import agent
import invoice_helpers as ih
import memory
import styles

ROOT = os.path.dirname(os.path.abspath(__file__))
st.set_page_config(
    page_title="AP Exception Agent · Hindsight Memory",
    page_icon="🧾",
    layout="wide",
    initial_sidebar_state="collapsed",
)
styles.inject_styles()

BADGE = {
    "approve": "✅ APPROVE",
    "approve_with_note": "✅ APPROVE (with note)",
    "request_info": "📨 REQUEST INFO",
    "reject": "⛔ REJECT",
    "hold_fraud": "🚨 HOLD - SUSPECTED FRAUD",
    "escalate": "🙋 ESCALATE TO HUMAN",
}
HUMAN_ACTIONS = ["approve", "approve_with_note", "request_info", "reject", "hold_fraud"]
APPROVERS = ["Priya Nair", "Rahul Mehta", "Vikram Shah", "Anjali Rao"]


# ------------------------------------------------------------------ data ---
@st.cache_data
def load_data():
    with open(os.path.join(ROOT, "data", "vendors.json"), encoding="utf-8") as f:
        vendors = {v["vendor_id"]: v for v in json.load(f)}
    with open(os.path.join(ROOT, "data", "demo_stream.json"), encoding="utf-8") as f:
        stream = json.load(f)
    return vendors, stream


@st.cache_resource
def get_client():
    return memory.get_client()


try:
    VENDORS, STREAM = load_data()
except FileNotFoundError:
    st.error("Data files not found. Run: `python data/generate.py`")
    st.stop()

bank_id = memory.current_bank()
ss = st.session_state
ss.setdefault("view", "landing")
ss.setdefault("scroll_top", False)
ss.setdefault("idx", 0)
ss.setdefault("decisions", {})          # seq -> agent decision
ss.setdefault("resolved", {})           # seq -> "auto" | human resolution dict
ss.setdefault("scores", {"on": {}, "off": {}})
ss.setdefault("reflection", "")
ss.setdefault("audit_log", [])          # chronological session events
ss.setdefault("custom_counter", 0)
ss.setdefault("custom_active", None)    # {"id": str, "invoice": dict, "vendor": dict}
ss.setdefault("custom_decision", None)
ss.setdefault("custom_resolved", None)
ss.setdefault("cf_vendor_mode", "Existing vendor")
ss.setdefault("cf_existing_vid", next(iter(VENDORS)))
ss.setdefault("cf_new_vname", "")
ss.setdefault("cf_new_vcat", "General")
ss.setdefault("cf_new_vterms", "Net 30")
ss.setdefault("cf_new_vbank", "6120")
ss.setdefault("cf_inv_num", "CUST-2026-1001")
ss.setdefault("cf_inv_date", date.today())
ss.setdefault("cf_po_num", "PO-74210")
ss.setdefault("cf_terms", "Net 30")
ss.setdefault("cf_po_amt", 200000)
ss.setdefault("cf_inv_amt", 205400)
ss.setdefault("cf_bank", "4821")
ss.setdefault("cf_exc_type", "FREIGHT_NOT_ON_PO")
ss.setdefault("cf_item_desc", "Goods / Services + Freight")
ss.setdefault(
    "cf_exc_detail",
    "Invoice includes a freight line of Rs 5,400 that is not on the PO (2.7% of PO value).",
)


# --------------------------------------------------------------- helpers ---
def log_audit(channel, inv, use_memory, action, confidence, guardrails, status, note=""):
    ss.audit_log.insert(0, {
        "Time": datetime.now().strftime("%H:%M:%S"),
        "Source": channel,
        "Invoice": inv["invoice_number"],
        "Vendor": inv["vendor_name"],
        "Exception": inv.get("exception_type") or "None",
        "Memory": "ON" if use_memory else "OFF",
        "Action": action,
        "Confidence": f"{confidence:.0%}" if confidence is not None else "-",
        "Guardrails": len(guardrails or []),
        "Status": status,
        "Note": (note or "")[:120],
    })


def run_agent_on_invoice(inv, vendor, client, use_memory, channel, stream_item=None):
    """Process one invoice, optionally score against stream ground truth, and retain auto-resolutions."""
    dec = agent.process_invoice(inv, vendor, client, bank_id, use_memory=use_memory)
    if stream_item is not None:
        ss.scores["on" if use_memory else "off"][stream_item["seq"]] = agent.score(dec, stream_item)

    retained_ok = False
    if use_memory and dec["action"] != "escalate" and dec.get("source") != "rule":
        try:
            agent.retain_agent_decision(client, bank_id, inv, dec)
            retained_ok = True
        except Exception as e:  # noqa: BLE001
            st.warning(f"Could not save this decision to memory: {e}")

    status = "Escalated" if dec["action"] == "escalate" else (
        "Auto-resolved (retained)" if retained_ok else "Auto-resolved"
    )
    log_audit(channel, inv, use_memory, dec["action"], dec["confidence"], dec.get("guardrails"), status, dec["reasoning"])
    return dec


def save_human_decision(inv, human, client, use_memory, channel, agent_action=None):
    """Save a human resolution or override to memory and append to the audit log."""
    is_override = bool(agent_action and agent_action not in ("escalate", human["action"]))
    if use_memory:
        agent.retain_human_decision(client, bank_id, inv, human, agent_action)
    status = "Human override (retained)" if (is_override and use_memory) else (
        "Human taught (retained)" if use_memory else "Human resolved (memory OFF)"
    )
    log_audit(channel, inv, use_memory, human["action"], 1.0, [], status, human["note"])


def render_scoreboard():
    for key, label in (("off", "Memory OFF (baseline)"), ("on", "Memory ON")):
        s = ss.scores[key]
        n = len(s)
        st.markdown(f"**{label}**")
        if n == 0:
            st.caption("Not run yet")
            continue
        auto = sum(v["auto"] for v in s.values())
        ok = sum(v["correct"] for v in s.values())
        c1, c2 = st.columns(2)
        c1.metric("Auto-resolved", f"{auto}/{n}")
        c2.metric("Correct", f"{ok}/{n}")


def render_invoice_card(inv, vendor=None):
    """Display structured invoice details cleanly."""
    c1, c2, c3 = st.columns(3)
    c1.metric("Invoice amount", f"Rs {inv['invoice_amount']:,}")
    c2.metric("PO amount", f"Rs {inv['po_amount']:,}" if inv.get("po_amount") else "NO PO")
    c3.metric("Terms", inv["payment_terms"])
    if inv.get("exception_type"):
        st.error(f"**{inv['exception_type']}**: {inv['exception_detail']}")
    else:
        st.success("No exception: passed automatic 3-way matching.")

    master_bank = vendor.get("bank_on_file_last4") if vendor else inv["bank_last4"]
    master_terms = vendor.get("contract_terms") if vendor else inv["payment_terms"]
    st.caption(
        f"Invoice no. `{inv['invoice_number']}` · dated `{inv['invoice_date']}` · "
        f"bank on invoice `*{inv['bank_last4']}` (master `*{master_bank}`) · contract `{master_terms}`"
    )
    st.dataframe(inv["line_items"], hide_index=True, width="stretch")


def render_decision_panel(inv, dec, res, key_prefix, client, use_memory, channel,
                          on_human_save, scripted_item=None):
    """Shared right-hand decision, memory citations, human-teaching, and override panel."""
    st.subheader(BADGE[dec["action"]])
    st.progress(dec["confidence"], text=f"Confidence {dec['confidence']:.0%}")
    st.write(dec["reasoning"])
    if dec.get("suggested_note"):
        st.caption(f"Note for the record: {dec['suggested_note']}")
    for g in dec.get("guardrails", []):
        st.warning(g)
    if dec.get("source") == "error":
        st.error("The LLM failed, so the agent escalated safely.")

    mems = dec.get("memories", [])
    with st.expander(f"🧠 Memories recalled from Hindsight ({len(mems)})", expanded=True):
        if not mems:
            st.caption("None: memory was off, or nothing relevant was found yet.")
        used = set(dec.get("memories_used", []))
        for i, m in enumerate(mems, 1):
            tag = "🔹 **used**" if i in used else "▫️"
            st.markdown(f"{tag} **[M{i}]** _{m['type']}_: {m['text']}")

    if dec["action"] == "escalate" and res is None:
        st.markdown("### 👤 Human decision needed")
        st.caption("Your decision is saved to Hindsight so the agent handles similar cases next time.")
        with st.form(f"human_{key_prefix}"):
            a = st.selectbox("Action", HUMAN_ACTIONS, index=1)
            who = st.selectbox("Approver", APPROVERS)
            note = st.text_area("Note (this is what the agent learns from)",
                                placeholder="e.g. Approved; freight up to 5% of PO value is acceptable.")
            if st.form_submit_button("Submit and teach the agent", type="primary"):
                if not note.strip():
                    st.warning("Please add a short note so the agent knows the rule to remember.")
                else:
                    human = {
                        "action": a,
                        "approver": who,
                        "note": note.strip(),
                        "outcome": "paid" if a in agent.PAYS_MONEY else "pending",
                        "resolved_on": inv["invoice_date"],
                    }
                    with st.spinner("Saving to memory..."):
                        save_human_decision(inv, human, client, use_memory, channel, dec.get("action"))
                        on_human_save(human)
                    st.rerun()

        if scripted_item is not None and st.button("⚡ Use scripted human answer (demo shortcut)",
                                                   key=f"scripted_{key_prefix}"):
            human = agent.scripted_human(scripted_item)
            with st.spinner("Saving to memory..."):
                save_human_decision(inv, human, client, use_memory, channel, dec.get("action"))
                on_human_save(human)
            st.rerun()

    elif isinstance(res, dict):
        st.success(
            f"Human resolved: **{res['action']}** by {res['approver']}. "
            + ("Saved to memory." if use_memory else "(memory off: not saved)")
        )
    elif res == "auto":
        st.success(
            "Resolved automatically."
            + (" Saved to memory." if use_memory and dec.get("source") != "rule" else "")
        )
        with st.expander("Disagree? Override the agent (it learns from the correction)"):
            with st.form(f"override_{key_prefix}"):
                a = st.selectbox("Correct action", HUMAN_ACTIONS)
                who = st.selectbox("Approver", APPROVERS, key=f"ov_who_{key_prefix}")
                note = st.text_area("Why?", key=f"ov_note_{key_prefix}",
                                    placeholder="Explain why the agent's action should be overridden.")
                if st.form_submit_button("Override"):
                    if not note.strip():
                        st.warning("Please enter a reason for the override.")
                    else:
                        human = {
                            "action": a,
                            "approver": who,
                            "note": note.strip(),
                            "outcome": "pending",
                            "resolved_on": inv["invoice_date"],
                        }
                        with st.spinner("Saving correction..."):
                            save_human_decision(inv, human, client, use_memory, channel, dec.get("action"))
                            on_human_save(human)
                        st.rerun()


# ===================================================================== ROUTER =====================================
if ss.pop("scroll_top", False):
    styles.scroll_to_top()

if ss.view == "landing":
    if styles.render_landing_page():
        ss.view = "workbench"
        ss.scroll_top = True
        st.rerun()
    st.stop()


# =================================================================== WORKBENCH ====================================
try:
    client = get_client()
except Exception as e:  # noqa: BLE001
    st.error(f"Could not connect to Hindsight: {e}\n\nCheck your `.env` file, then run `python check_setup.py`.")
    if st.button("← Back to Overview"):
        ss.view = "landing"
        st.rerun()
    st.stop()

# ---------------------------------------------------------------- sidebar ---
with st.sidebar:
    if st.button("← Back to Overview", width="stretch"):
        ss.view = "landing"
        ss.scroll_top = True
        st.rerun()
    st.title("🧾 AP Exception Agent")
    st.caption("Powered by Hindsight memory")
    use_memory = st.toggle(
        "🧠 Memory ON",
        value=True,
        help="Turn OFF to see the generic agent that has no company history.",
    )
    st.caption(f"Memory bank: `{bank_id}`")
    st.divider()
    render_scoreboard()
    st.divider()

    if st.button("▶ Baseline: all 14 with memory OFF", width="stretch"):
        ss.scores["off"] = {}
        bar = st.progress(0.0, text="Running baseline...")
        for i, item in enumerate(STREAM):
            inv = item["invoice"]
            run_agent_on_invoice(inv, VENDORS[inv["vendor_id"]], client, False, f"Baseline #{item['seq']}", item)
            bar.progress((i + 1) / len(STREAM), text=f"Baseline {i + 1}/{len(STREAM)}")
        bar.empty()
        st.rerun()

    if st.button("⏩ Auto-play rest with memory ON", width="stretch",
                 help="Simulates a human approver using scripted answers whenever the agent escalates."):
        bar = st.progress(0.0, text="Auto-playing...")
        todo = [it for it in STREAM if it["seq"] > ss.idx]
        for i, item in enumerate(todo):
            inv = item["invoice"]
            dec = run_agent_on_invoice(inv, VENDORS[inv["vendor_id"]], client, True, f"Queue #{item['seq']}", item)
            ss.decisions[item["seq"]] = dec
            if dec["action"] == "escalate":
                human = agent.scripted_human(item)
                save_human_decision(inv, human, client, True, f"Queue #{item['seq']}", dec["action"])
                ss.resolved[item["seq"]] = human
            else:
                ss.resolved[item["seq"]] = "auto"
            bar.progress((i + 1) / len(todo), text=f"Auto-play {i + 1}/{len(todo)}")
        ss.idx = len(STREAM)
        bar.empty()
        st.rerun()

    if st.button("↺ Restart walkthrough (keeps memory)", width="stretch"):
        ss.idx, ss.decisions, ss.resolved = 0, {}, {}
        ss.scores["on"] = {}
        st.rerun()
    st.caption("For a clean reset (forget live learnings), run `python seed.py` again.")


# ---------------------------------------------------------------- header ---
st.markdown(
    '<div class="ap-wb-banner">'
    '<h2>🧾 Accounts Payable Exception Workbench</h2>'
    '<p>Compare stateless baseline vs. Hindsight episodic memory, test custom/uploaded invoices live, '
    'and inspect every decision in the session audit log.</p>'
    '</div>',
    unsafe_allow_html=True,
)

tab_queue, tab_custom, tab_audit = st.tabs([
    "📋 Invoice Queue (14)",
    "📤 Custom / Upload Invoice",
    "📊 Memory & Audit Log",
])


# ============================================================ TAB 1: QUEUE ========================================
with tab_queue:
    st.progress(
        min(ss.idx, len(STREAM)) / len(STREAM),
        text=f"Invoice {min(ss.idx + 1, len(STREAM))} of {len(STREAM)}",
    )

    if ss.idx >= len(STREAM):
        st.success("All 14 invoices processed. Compare the scoreboards in the sidebar or inspect the Audit Log tab.")
        rows = []
        for item in STREAM:
            sq = item["seq"]
            d = ss.decisions.get(sq)
            rows.append({
                "#": sq,
                "Vendor": item["invoice"]["vendor_name"],
                "Exception": item["invoice"]["exception_type"] or "-",
                "Agent (memory ON)": d["action"] if d else "-",
                "Expected": item["ground_truth"]["expected_action"],
                "Baseline (memory OFF)": ss.scores["off"].get(sq, {}).get("agent_action", "-"),
            })
        st.dataframe(rows, hide_index=True, width="stretch")
    else:
        item = STREAM[ss.idx]
        inv = item["invoice"]
        seq = item["seq"]
        vendor = VENDORS[inv["vendor_id"]]

        left, right = st.columns([1, 1.15], gap="large")
        with left:
            st.subheader(f"#{seq} · {inv['vendor_name']}")
            render_invoice_card(inv, vendor)
            with st.expander("🎬 Presenter note"):
                st.write(item["scenario"])
                st.write(f"Expected: **{item['ground_truth']['expected_action']}** — {item['ground_truth']['why']}")

        with right:
            dec = ss.decisions.get(seq)
            if dec is None:
                st.subheader("Agent Ready")
                st.write(
                    "Memory is **ON**: the agent will recall vendor history and learned limits first."
                    if use_memory else
                    "Memory is **OFF**: the agent has no company history."
                )
                if st.button("🤖 Run agent on this invoice", type="primary", key=f"run_q_{seq}"):
                    with st.spinner("Recalling memories and deciding..."):
                        dec = run_agent_on_invoice(inv, vendor, client, use_memory, f"Queue #{seq}", item)
                        ss.decisions[seq] = dec
                        if dec["action"] != "escalate":
                            ss.resolved[seq] = "auto"
                    st.rerun()
            else:
                def _on_q_human(human_dict, _seq=seq):
                    ss.resolved[_seq] = human_dict

                render_decision_panel(
                    inv=inv,
                    dec=dec,
                    res=ss.resolved.get(seq),
                    key_prefix=f"q_{seq}",
                    client=client,
                    use_memory=use_memory,
                    channel=f"Queue #{seq}",
                    on_human_save=_on_q_human,
                    scripted_item=item,
                )
                if seq in ss.resolved:
                    if st.button("Next invoice →", type="primary", key=f"next_q_{seq}"):
                        ss.idx += 1
                        st.rerun()


# ============================================================ TAB 2: CUSTOM =======================================
with tab_custom:
    st.subheader("Test Any Custom or Uploaded Invoice Live")
    st.caption(
        "Upload a `.json` / `.txt` invoice or build one below (including for brand-new vendors). "
        "Any human resolution or override is retained in Hindsight memory so you can re-test immediately."
    )

    mode_upload, mode_builder = st.tabs(["📎 Upload Invoice File", "✍️ Custom Invoice Builder"])

    with mode_upload:
        col_up, col_tpl = st.columns([2, 1])
        with col_tpl:
            st.download_button(
                "⬇ Download sample JSON",
                data=json.dumps(ih.SAMPLE_UPLOAD_TEMPLATE, indent=2),
                file_name="sample_invoice.json",
                mime="application/json",
                width="stretch",
            )
            st.caption("Supports `.json` invoices or `Key: Value` `.txt` invoices.")
        with col_up:
            uploaded = st.file_uploader("Upload invoice (.json or .txt)", type=["json", "txt"])

        if uploaded is not None:
            if st.button("Load uploaded invoice", type="primary", key="load_upload_btn"):
                ss.custom_counter += 1
                inv_u, vend_u, err = ih.parse_uploaded_invoice(
                    uploaded.getvalue(), uploaded.name, VENDORS, seq_num=ss.custom_counter
                )
                if err:
                    st.error(err)
                else:
                    ss.custom_active = {"id": f"c_{ss.custom_counter}", "invoice": inv_u, "vendor": vend_u}
                    ss.custom_decision = None
                    ss.custom_resolved = None
                    st.rerun()

    with mode_builder:
        st.caption("Quick presets:")
        pcols = st.columns(len(ih.CUSTOM_PRESETS))
        for pcol, (pname, pdata) in zip(pcols, ih.CUSTOM_PRESETS.items()):
            if pcol.button(pname, width="stretch"):
                ss["cf_vendor_mode"] = "Existing vendor" if pdata["vendor_mode"] == "existing" else "Brand-new vendor"
                if pdata["vendor_mode"] == "existing":
                    v = VENDORS[pdata["vendor_id"]]
                    ss["cf_existing_vid"] = pdata["vendor_id"]
                    ss["cf_new_vname"] = ""
                    ss["cf_new_vcat"] = v["category"]
                    ss["cf_new_vterms"] = v["contract_terms"]
                    ss["cf_new_vbank"] = v["bank_on_file_last4"]
                else:
                    ss["cf_new_vname"] = pdata["vendor_name"]
                    ss["cf_new_vcat"] = pdata["vendor_category"]
                    ss["cf_new_vterms"] = pdata["vendor_terms"]
                    ss["cf_new_vbank"] = pdata["vendor_bank"]
                ss["cf_inv_num"] = pdata["invoice_number"]
                ss["cf_po_num"] = pdata["po_number"]
                ss["cf_po_amt"] = int(pdata["po_amount"])
                ss["cf_inv_amt"] = int(pdata["invoice_amount"])
                ss["cf_terms"] = pdata["payment_terms"]
                ss["cf_bank"] = pdata["bank_last4"]
                ss["cf_exc_type"] = pdata["exception_type"]
                ss["cf_exc_detail"] = pdata["exception_detail"]
                ss["cf_item_desc"] = pdata["item_desc"]
                st.rerun()

        vendor_mode = st.radio(
            "Vendor type",
            ["Existing vendor", "Brand-new vendor"],
            horizontal=True,
            key="cf_vendor_mode",
        )

        with st.form("custom_invoice_form"):
            if vendor_mode == "Existing vendor":
                vid_options = list(VENDORS.keys())
                sel_vid = st.selectbox(
                    "Vendor",
                    vid_options,
                    format_func=lambda k: f"{VENDORS[k]['name']} ({k} · bank *{VENDORS[k]['bank_on_file_last4']} · {VENDORS[k]['contract_terms']})",
                    key="cf_existing_vid",
                )
                selected_vendor = VENDORS[sel_vid]
            else:
                vc1, vc2, vc3, vc4 = st.columns(4)
                new_vname = vc1.text_input("New vendor name", key="cf_new_vname", placeholder="e.g. Horizon Steel Works")
                new_vcat = vc2.text_input("Category", key="cf_new_vcat")
                new_vterms = vc3.selectbox("Contract terms", ["Net 15", "Net 30", "Net 45", "Net 60"], key="cf_new_vterms")
                new_vbank = vc4.text_input("Bank on file (last 4)", max_chars=4, key="cf_new_vbank")

            fc1, fc2, fc3, fc4 = st.columns(4)
            inv_num = fc1.text_input("Invoice number", key="cf_inv_num")
            inv_date = fc2.date_input("Invoice date", key="cf_inv_date")
            po_num = fc3.text_input("PO number (blank if missing)", key="cf_po_num")
            terms = fc4.text_input("Terms on invoice", key="cf_terms")

            fc5, fc6, fc7, fc8 = st.columns(4)
            po_amt = fc5.number_input("PO amount (INR, 0 if no PO)", min_value=0, step=1000, key="cf_po_amt")
            inv_amt = fc6.number_input("Invoice amount (INR)", min_value=1, step=1000, key="cf_inv_amt")
            bank_last4 = fc7.text_input("Bank last 4 on invoice", max_chars=4, key="cf_bank")
            exc_type = fc8.selectbox("Exception type", ih.EXCEPTION_TYPES, key="cf_exc_type")

            item_desc = st.text_input("Line item summary", key="cf_item_desc")
            exc_detail = st.text_input("Exception detail", key="cf_exc_detail")

            if st.form_submit_button("Stage Custom Invoice →", type="primary"):
                ss.custom_counter += 1
                if vendor_mode == "Existing vendor":
                    vend_obj = selected_vendor
                else:
                    vend_obj = ih.resolve_vendor_record(
                        VENDORS,
                        vendor_name=new_vname or "Custom New Vendor",
                        category=new_vcat,
                        contract_terms=new_vterms,
                        bank_on_file_last4=new_vbank,
                    )
                try:
                    inv_obj = ih.normalize_invoice({
                        "invoice_number": inv_num,
                        "invoice_date": inv_date.isoformat(),
                        "po_number": po_num,
                        "po_amount": po_amt if po_amt > 0 else None,
                        "invoice_amount": inv_amt,
                        "payment_terms": terms,
                        "bank_last4": bank_last4,
                        "exception_type": exc_type,
                        "exception_detail": exc_detail,
                        "item_desc": item_desc,
                    }, vend_obj, seq_num=ss.custom_counter)
                    ss.custom_active = {"id": f"c_{ss.custom_counter}", "invoice": inv_obj, "vendor": vend_obj}
                    ss.custom_decision = None
                    ss.custom_resolved = None
                    st.rerun()
                except ValueError as err:
                    st.error(str(err))

    if ss.custom_active is not None:
        st.divider()
        c_inv = ss.custom_active["invoice"]
        c_vend = ss.custom_active["vendor"]
        c_id = ss.custom_active["id"]

        cl, cr = st.columns([1, 1.15], gap="large")
        with cl:
            st.subheader(f"Custom · {c_inv['vendor_name']}")
            render_invoice_card(c_inv, c_vend)
        with cr:
            if ss.custom_decision is None:
                st.subheader("Agent Ready")
                st.write(
                    "Memory is **ON**: the agent will query Hindsight for this vendor and similar exceptions."
                    if use_memory else
                    "Memory is **OFF**: running without company history."
                )
                if st.button("🤖 Run Agent on Custom Invoice", type="primary", key=f"run_{c_id}"):
                    with st.spinner("Recalling memories and deciding..."):
                        dec = run_agent_on_invoice(c_inv, c_vend, client, use_memory, "Custom Invoice")
                        ss.custom_decision = dec
                        if dec["action"] != "escalate":
                            ss.custom_resolved = "auto"
                    st.rerun()
            else:
                def _on_custom_human(human_dict):
                    ss.custom_resolved = human_dict

                render_decision_panel(
                    inv=c_inv,
                    dec=ss.custom_decision,
                    res=ss.custom_resolved,
                    key_prefix=c_id,
                    client=client,
                    use_memory=use_memory,
                    channel="Custom Invoice",
                    on_human_save=_on_custom_human,
                )


# ============================================================ TAB 3: AUDIT & MEMORY ===============================
with tab_audit:
    st.subheader("Ask the Memory (Hindsight Reflect)")
    st.caption("Reason across all retained memories — vendor habits, learned limits, overrides, and fraud signals.")
    q_cols = st.columns(3)
    sample_qs = [
        "Which vendors changed bank details?",
        "What tolerance limits have approvers approved?",
        "Which vendors were learned live or overridden?",
    ]
    for qc, sq in zip(q_cols, sample_qs):
        if qc.button(sq, width="stretch"):
            with st.spinner("Reflecting over all memories..."):
                try:
                    ss.reflection = memory.reflect(client, bank_id, sq)
                except Exception as e:  # noqa: BLE001
                    ss.reflection = f"Reflect failed: {e}"

    q_input = st.text_input("Custom question", placeholder="e.g. Summarize all suspicious activity for Vertex Cleaning Co")
    if st.button("Ask Hindsight", type="primary") and q_input.strip():
        with st.spinner("Reflecting over all memories..."):
            try:
                ss.reflection = memory.reflect(client, bank_id, q_input.strip())
            except Exception as e:  # noqa: BLE001
                ss.reflection = f"Reflect failed: {e}"
    if ss.reflection:
        st.info(ss.reflection)

    st.divider()
    st.subheader("Session Audit Log")
    if not ss.audit_log:
        st.caption("No invoices processed in this session yet. Run an invoice from the Queue or Custom tabs.")
    else:
        total_ev = len(ss.audit_log)
        auto_ev = sum(1 for r in ss.audit_log if "Auto-resolved" in r["Status"])
        human_ev = sum(1 for r in ss.audit_log if "Human" in r["Status"])
        guard_ev = sum(r["Guardrails"] for r in ss.audit_log)

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Events Logged", total_ev)
        m2.metric("Auto-Resolutions", auto_ev)
        m3.metric("Human Teach / Overrides", human_ev)
        m4.metric("Guardrail Triggers", guard_ev)

        st.dataframe(ss.audit_log, hide_index=True, width="stretch")

    st.divider()
    st.subheader("Band AI Desktop Room Integration (`band-sdk`)")
    has_env_band = bool(os.getenv("BAND_AGENT_ID") and os.getenv("BAND_API_KEY"))
    has_yaml_band = os.path.exists(os.path.join(ROOT, "agent_config.yaml"))
    if has_env_band or has_yaml_band:
        src_lbl = ".env (BAND_AGENT_ID / BAND_API_KEY)" if has_env_band else "agent_config.yaml"
        st.success(f"Band agent credentials detected via `{src_lbl}`. Ready to connect `band_agent.py` to your Band Room.")
    else:
        st.info(
            "Add `BAND_AGENT_ID` and `BAND_API_KEY` to `.env` (or copy `agent_config.example.yaml` to "
            "`agent_config.yaml`) after creating an agent seat in Band Desktop / app.band.ai."
        )
    st.code(
        "# Start the Band Room agent listener:\n"
        "python band_agent.py\n\n"
        "# Then @mention the agent inside your Band Desktop room:\n"
        "@ap-agent check #1\n"
        "@ap-agent teach approve_with_note Freight up to 5% is acceptable\n"
        "@ap-agent ask Which vendors changed bank details?",
        language="bash",
    )

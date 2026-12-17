"""
styles.py - Custom CSS and scrollable landing page sections for the AP Exception Agent.
"""
import streamlit as st


CUSTOM_CSS = """
<style>
/* Clean layout spacing */
.block-container {
    padding-top: 2rem;
    padding-bottom: 3rem;
    max-width: 1200px;
}

/* Landing Hero */
.ap-hero {
    background: linear-gradient(135deg, #0b132b 0%, #1c2541 55%, #112240 100%);
    border: 1px solid rgba(56, 189, 248, 0.25);
    border-radius: 18px;
    padding: 3rem 2.5rem;
    margin-bottom: 1.75rem;
    color: #f8fafc;
    box-shadow: 0 18px 40px rgba(2, 6, 23, 0.28);
}
.ap-pill {
    display: inline-block;
    background: rgba(56, 189, 248, 0.16);
    color: #7dd3fc;
    border: 1px solid rgba(56, 189, 248, 0.35);
    padding: 0.3rem 0.85rem;
    border-radius: 999px;
    font-size: 0.82rem;
    font-weight: 600;
    letter-spacing: 0.03em;
    margin-bottom: 1rem;
}
.ap-hero-title {
    font-size: 2.55rem;
    font-weight: 800;
    line-height: 1.15;
    margin: 0 0 0.85rem 0;
    color: #ffffff;
}
.ap-hero-sub {
    font-size: 1.12rem;
    line-height: 1.6;
    color: #cbd5e1;
    max-width: 780px;
    margin: 0 0 1.6rem 0;
}
.ap-stat-row {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 1rem;
    margin-top: 1.25rem;
}
.ap-stat {
    background: rgba(15, 23, 42, 0.65);
    border: 1px solid rgba(148, 163, 184, 0.2);
    border-radius: 12px;
    padding: 1rem 1.15rem;
}
.ap-stat-val {
    font-size: 1.55rem;
    font-weight: 800;
    color: #38bdf8;
    line-height: 1.2;
}
.ap-stat-lbl {
    font-size: 0.85rem;
    color: #cbd5e1;
    margin-top: 0.25rem;
}

/* Section Headers */
.ap-section-title {
    font-size: 1.45rem;
    font-weight: 750;
    margin: 2rem 0 0.4rem 0;
}
.ap-section-sub {
    opacity: 0.82;
    font-size: 0.98rem;
    margin-bottom: 1.1rem;
}

/* Cards */
.ap-grid-3 {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 1rem;
    margin-bottom: 1.25rem;
}
.ap-grid-2 {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 1rem;
    margin-bottom: 1.25rem;
}
.ap-card {
    background: #111827;
    color: #f1f5f9;
    border: 1px solid rgba(148, 163, 184, 0.22);
    border-radius: 14px;
    padding: 1.35rem;
    height: 100%;
}
.ap-card-accent {
    border-top: 3px solid #38bdf8;
}
.ap-card-green {
    border-top: 3px solid #10b981;
}
.ap-card-amber {
    border-top: 3px solid #f59e0b;
}
.ap-card-red {
    border-top: 3px solid #ef4444;
}
.ap-card h4 {
    margin: 0 0 0.45rem 0;
    font-size: 1.05rem;
    font-weight: 700;
    color: #ffffff;
}
.ap-card p {
    margin: 0;
    font-size: 0.92rem;
    line-height: 1.55;
    color: #cbd5e1;
}
.ap-step-num {
    display: inline-block;
    font-size: 0.76rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: #38bdf8;
    margin-bottom: 0.45rem;
}

/* Flow banner */
.ap-flow-box {
    background: linear-gradient(90deg, rgba(16, 185, 129, 0.12), rgba(56, 189, 248, 0.12));
    border: 1px solid rgba(56, 189, 248, 0.28);
    border-radius: 14px;
    padding: 1.35rem 1.5rem;
    margin: 1rem 0 1.5rem 0;
}
.ap-cta-box {
    background: linear-gradient(135deg, #0f172a 0%, #1e293b 100%);
    color: #f8fafc;
    border: 1px solid rgba(56, 189, 248, 0.35);
    border-radius: 16px;
    padding: 2rem;
    text-align: center;
    margin-top: 1.75rem;
    margin-bottom: 1rem;
}
.ap-cta-box h3 {
    margin: 0 0 0.45rem 0;
    color: #ffffff;
    font-size: 1.45rem;
}
.ap-cta-box p {
    margin: 0 auto;
    max-width: 640px;
    color: #cbd5e1;
    font-size: 0.96rem;
}

/* Workbench header banner */
.ap-wb-banner {
    background: linear-gradient(90deg, #0b132b, #1c2541);
    color: #f8fafc;
    border: 1px solid rgba(56, 189, 248, 0.25);
    border-radius: 14px;
    padding: 1.1rem 1.4rem;
    margin-bottom: 1rem;
}
.ap-wb-banner h2 {
    margin: 0;
    font-size: 1.35rem;
    color: #ffffff;
}
.ap-wb-banner p {
    margin: 0.2rem 0 0 0;
    font-size: 0.9rem;
    color: #cbd5e1;
}

@media (max-width: 768px) {
    .ap-stat-row, .ap-grid-3, .ap-grid-2 {
        grid-template-columns: 1fr;
    }
    .ap-hero {
        padding: 2rem 1.35rem;
    }
    .ap-hero-title {
        font-size: 1.85rem;
    }
}
</style>
"""


def inject_styles():
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)


def scroll_to_top():
    """Best-effort scroll to top after switching views."""
    st.iframe(
        """
        <script>
        try {
            const doc = window.parent.document;
            for (const sel of ['[data-testid="stMain"]', 'section.main', '.main']) {
                const el = doc.querySelector(sel);
                if (el) el.scrollTo({top: 0, behavior: 'instant'});
            }
            window.parent.scrollTo(0, 0);
        } catch (e) {}
        </script>
        """,
        height=1,
    )


def render_landing_page() -> bool:
    """Render the scrollable product overview landing page.

    Returns True when the user clicks the bottom CTA button to launch the working process.
    """
    st.markdown(
        '<div class="ap-hero">'
        '<div class="ap-pill">AP EXCEPTION AGENT · EPISODIC MEMORY + HARD GUARDRAILS</div>'
        '<div class="ap-hero-title">An Accounts Payable Agent That Actually Remembers.</div>'
        '<p class="ap-hero-sub">'
        'Finance teams lose hours resolving the exact same invoice exceptions every week — '
        'unlisted freight lines, minor price drifts, missing PO numbers, and duplicate bills. '
        'Generic AI agents have amnesia and escalate everything. This agent remembers every human '
        'resolution, enforces strict fraud guardrails, and gets smarter with every invoice.'
        '</p>'
        '<div class="ap-stat-row">'
        '<div class="ap-stat"><div class="ap-stat-val">Memory OFF → ON</div>'
        '<div class="ap-stat-lbl">Side-by-side baseline comparison on live invoices</div></div>'
        '<div class="ap-stat"><div class="ap-stat-val">Live Learning</div>'
        '<div class="ap-stat-lbl">New vendors &amp; human overrides retained immediately</div></div>'
        '<div class="ap-stat"><div class="ap-stat-val">Code Guardrails</div>'
        '<div class="ap-stat-lbl">Zero blind payments; fraud &amp; low-confidence locks</div></div>'
        '</div>'
        '</div>',
        unsafe_allow_html=True,
    )

    st.markdown('<div class="ap-section-title">Why Existing AP Automation Breaks</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="ap-section-sub">Stateless LLMs and rigid rules fail on real-world vendor quirks.</div>',
        unsafe_allow_html=True,
    )
    st.markdown(
        '<div class="ap-grid-2">'
        '<div class="ap-card ap-card-amber">'
        '<h4>Before: Stateless Agents Escalate Everything</h4>'
        '<p>Without company memory, an agent seeing a 2.1% price drift or a separate freight charge '
        'has no idea whether your team allows it. Senior approvers answer the exact same questions every month.</p>'
        '</div>'
        '<div class="ap-card ap-card-green">'
        '<h4>After: Precedent-Driven Resolution</h4>'
        '<p>Powered by <strong>Hindsight</strong>, the agent recalls how your approvers handled that specific '
        'vendor and exception before — citing exact memories and stopping when an amount exceeds learned limits.</p>'
        '</div>'
        '</div>',
        unsafe_allow_html=True,
    )

    st.markdown('<div class="ap-section-title">How It Works: The 3-Step Loop</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="ap-section-sub">Every exception passes through memory recall, grounded LLM reasoning, and deterministic code guardrails.</div>',
        unsafe_allow_html=True,
    )
    st.markdown(
        '<div class="ap-grid-3">'
        '<div class="ap-card ap-card-accent">'
        '<div class="ap-step-num">Step 1 · Recall &amp; Reflect</div>'
        '<h4>Retrieve Vendor Precedent</h4>'
        '<p>Before deciding, Hindsight recalls the vendor’s invoice history and tolerance limits, and reflects '
        'across all memories to spot fraud patterns like repeated bank-account changes.</p>'
        '</div>'
        '<div class="ap-card ap-card-accent">'
        '<div class="ap-step-num">Step 2 · Decide &amp; Guard</div>'
        '<h4>AI Reasoning + Hard Locks</h4>'
        '<p>Groq proposes an action citing <code>[M#]</code> memories. Python guardrails enforce safety: '
        'bank changes always hold for fraud, no precedent means escalate, and confidence &lt; 70% escalates.</p>'
        '</div>'
        '<div class="ap-card ap-card-accent">'
        '<div class="ap-step-num">Step 3 · Retain &amp; Override</div>'
        '<h4>Learn Live From Humans</h4>'
        '<p>When a human resolves an escalation — or overrides the agent — that correction is retained in memory '
        'so the agent handles the next invoice autonomously.</p>'
        '</div>'
        '</div>',
        unsafe_allow_html=True,
    )

    st.markdown('<div class="ap-section-title">What You Can Test Inside the Workbench</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="ap-grid-3">'
        '<div class="ap-card">'
        '<h4>1. 14-Invoice Queue + Baseline</h4>'
        '<p>Toggle Memory OFF vs. ON to compare auto-resolution and accuracy across real scenarios: '
        'new vendors, duplicate traps, tolerance boundaries, and fraud holds.</p>'
        '</div>'
        '<div class="ap-card">'
        '<h4>2. Custom / Uploaded Invoices</h4>'
        '<p>Upload a JSON/text invoice or build a custom invoice for any vendor — including brand-new ones — '
        'and watch the agent decide, escalate, and learn live.</p>'
        '</div>'
        '<div class="ap-card">'
        '<h4>3. Audit Log, Reflect &amp; Band AI Room</h4>'
        '<p>Inspect every decision and guardrail in a live audit timeline, query the full memory bank '
        'in plain English, or collaborate with <code>@ap-agent</code> directly inside a Band AI Desktop room.</p>'
        '</div>'
        '</div>',
        unsafe_allow_html=True,
    )

    st.markdown(
        '<div class="ap-cta-box">'
        '<h3>Ready to see the agent in action?</h3>'
        '<p>Enter the live AP Workbench to run the Memory OFF vs. ON benchmark, '
        'test custom uploaded invoices, and watch the agent learn from your decisions.</p>'
        '</div>',
        unsafe_allow_html=True,
    )

    col_l, col_c, col_r = st.columns([1, 1.4, 1])
    with col_c:
        return st.button("Launch Live Workbench →", type="primary", width="stretch", key="launch_workbench_btn")

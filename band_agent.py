"""
band_agent.py - Band AI Room runtime for the AP Exception Agent (Option B).

Connects the Hindsight-backed AP Exception Agent directly into a Band Room via `band-sdk`
so humans and peer agents can @mention it to process invoices, teach rules, override decisions,
and query the company memory bank in real time.

Credentials (use either):
  1. Environment / .env: BAND_AGENT_ID and BAND_API_KEY
  2. YAML file: agent_config.yaml under key `ap_agent` (see agent_config.example.yaml)

Run:
  python band_agent.py
"""
import asyncio
import json
import logging
import os
import re

from dotenv import load_dotenv

import agent
import invoice_helpers as ih
import memory

try:
    from band import Agent, PlatformMessage
    from band.core.simple_adapter import SimpleAdapter
except ImportError as exc:  # pragma: no cover
    raise SystemExit("band-sdk is required. Install with: pip install band-sdk") from exc

ROOT = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(ROOT, ".env"))
DEFAULT_CONFIG_PATH = os.path.join(ROOT, "agent_config.yaml")

logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("ap-band-agent")


def load_demo_assets():
    with open(os.path.join(ROOT, "data", "vendors.json"), encoding="utf-8") as f:
        vendors = {v["vendor_id"]: v for v in json.load(f)}
    with open(os.path.join(ROOT, "data", "demo_stream.json"), encoding="utf-8") as f:
        stream = {item["seq"]: item for item in json.load(f)}
    return vendors, stream


def strip_mentions(text: str) -> str:
    """Remove Band @mentions (@[[uuid]], @owner/handle, or @Agent Name) from a room message."""
    cleaned = text or ""
    cleaned = re.sub(r"@\[\[[^\]]+\]\]", "", cleaned)
    cleaned = re.sub(r"(?i)@AP\s+Exception\s+Agent", "", cleaned)
    cleaned = re.sub(r"@\S+", "", cleaned)
    return cleaned.strip()


def format_decision_reply(inv: dict, dec: dict) -> str:
    """Format an AP agent decision cleanly for a Band Room message."""
    lines = [
        f"**Invoice {inv['invoice_number']}** · {inv['vendor_name']} · **Rs {inv['invoice_amount']:,}**",
        f"**Action:** `{dec['action']}` (confidence `{dec['confidence']:.0%}`)",
        f"**Reasoning:** {dec['reasoning']}",
    ]
    if dec.get("suggested_note"):
        lines.append(f"**Suggested Note:** {dec['suggested_note']}")
    if dec.get("guardrails"):
        lines.append("**Guardrails:** " + " | ".join(dec["guardrails"]))

    mems = dec.get("memories") or []
    used = set(dec.get("memories_used") or [])
    if mems:
        cited = [f"[M{i}] {m['text'][:140]}" for i, m in enumerate(mems, 1) if not used or i in used]
        lines.append("**Recalled Precedent:**\n- " + "\n- ".join(cited[:3]))

    if dec["action"] == "escalate":
        lines.append(
            "_Escalated to human._ Reply with `@ap-agent teach <action> <note>` "
            "(e.g. `teach approve_with_note Freight up to 5% is acceptable`) so I learn this rule."
        )
    else:
        lines.append("_Decision retained in Hindsight memory. Reply `@ap-agent override <action> <why>` to correct._")
    return "\n".join(lines)


class APBandAdapter(SimpleAdapter[list]):
    """Band SimpleAdapter bridging room @mentions to the Hindsight AP Exception Agent."""

    def __init__(self, hindsight_client=None, bank_id=None, llm=None, vendors=None, stream=None):
        super().__init__()
        self.client = hindsight_client or memory.get_client()
        self.bank_id = bank_id or memory.current_bank()
        self.llm = llm or agent.groq_llm
        if vendors is None or stream is None:
            loaded_vendors, loaded_stream = load_demo_assets()
            self.vendors = vendors if vendors is not None else loaded_vendors
            self.stream = stream if stream is not None else loaded_stream
        else:
            self.vendors = vendors
            self.stream = stream
        self.room_last = {}  # room_id -> {"invoice": dict, "decision": dict}
        self.custom_seq = 0

    def _help_text(self) -> str:
        return (
            "I'm the **AP Exception Agent** (powered by Hindsight memory).\n"
            "Try one of these commands:\n"
            "- `@ap-agent check #1` (or `#1`–`#14`) — run me on a demo invoice\n"
            "- `@ap-agent process {json}` or `Vendor: ..., Invoice Amount: ...` — evaluate a custom invoice\n"
            "- `@ap-agent teach <action> <note>` — teach me after an escalation (actions: `approve`, `approve_with_note`, `request_info`, `reject`, `hold_fraud`)\n"
            "- `@ap-agent override <action> <note>` — correct my last decision (`override` memory)\n"
            "- `@ap-agent ask <question>` — reflect across all Hindsight memories"
        )

    async def _handle_teach_or_override(self, room_id: str, cmd: str, action: str, note: str, sender_name: str) -> str:
        if action not in agent.ACTIONS or action == "escalate":
            valid = ", ".join(sorted(a for a in agent.ACTIONS if a != "escalate"))
            return f"Invalid action `{action}`. Choose one of: {valid}."
        state = self.room_last.get(room_id)
        if not state:
            return "No invoice has been processed in this room yet. Run `check #1` or `process ...` first."
        if not note.strip():
            return "Please include a short rule/note after the action so I know what to remember."

        inv = state["invoice"]
        prev_action = state["decision"]["action"]
        human = {
            "action": action,
            "approver": sender_name or "Band Reviewer",
            "note": note.strip(),
            "outcome": "paid" if action in agent.PAYS_MONEY else "pending",
            "resolved_on": inv["invoice_date"],
        }
        await asyncio.to_thread(
            agent.retain_human_decision,
            self.client,
            self.bank_id,
            inv,
            human,
            prev_action if cmd == "override" else "escalate",
        )
        kind = "CORRECTION (override)" if (cmd == "override" and prev_action != action) else "human resolution"
        return (
            f"Saved **{kind}** for invoice `{inv['invoice_number']}` ({inv['vendor_name']}): "
            f"`{action}` by {human['approver']}. Note retained in Hindsight bank `{self.bank_id}`."
        )

    async def _run_invoice(self, room_id: str, inv: dict, vendor: dict) -> str:
        dec = await asyncio.to_thread(
            agent.process_invoice,
            inv,
            vendor,
            self.client,
            self.bank_id,
            True,
            self.llm,
        )
        self.room_last[room_id] = {"invoice": inv, "decision": dec}
        if dec["action"] != "escalate" and dec.get("source") != "rule":
            try:
                await asyncio.to_thread(agent.retain_agent_decision, self.client, self.bank_id, inv, dec)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to retain agent decision to Hindsight: %s", exc)
        return format_decision_reply(inv, dec)

    async def handle_command(self, raw_text: str, room_id: str, sender_name: str) -> str:
        text = strip_mentions(raw_text)
        if not text or text.lower() in {"help", "hi", "hello", "commands"}:
            return self._help_text()

        # 1. ask / reflect
        m_ask = re.match(r"^(?:ask|reflect)\b[:\s]+(.+)$", text, flags=re.I | re.S)
        if m_ask:
            answer = await asyncio.to_thread(memory.reflect, self.client, self.bank_id, m_ask.group(1).strip())
            return f"**Hindsight Reflect:**\n{answer}"

        # 2. teach / override
        m_teach = re.match(r"^(teach|override|resolve)\s+([a-z_]+)\s+(.+)$", text, flags=re.I | re.S)
        if m_teach:
            return await self._handle_teach_or_override(
                room_id,
                m_teach.group(1).lower(),
                m_teach.group(2).lower(),
                m_teach.group(3),
                sender_name,
            )

        # 3. demo invoice by sequence number (#1 .. #14)
        m_seq = re.match(r"^(?:check|run|process|invoice)?\s*#(\d+)\b", text, flags=re.I)
        if m_seq:
            seq = int(m_seq.group(1))
            item = self.stream.get(seq)
            if not item:
                return f"Invoice `#{seq}` not found. Available demo invoices: `#1` through `#{len(self.stream)}`."
            inv = item["invoice"]
            return await self._run_invoice(room_id, inv, self.vendors[inv["vendor_id"]])

        # 4. custom JSON or Key:Value invoice inline
        body = re.sub(r"^(?:process|check|invoice)\b[:\s]*", "", text, flags=re.I).strip()
        if body.startswith("{") or ("invoice" in body.lower() and ":" in body) or ("amount" in body.lower() and ":" in body):
            self.custom_seq += 1
            fname = "room_invoice.json" if body.startswith("{") else "room_invoice.txt"
            inv, vendor, err = ih.parse_uploaded_invoice(body.encode("utf-8"), fname, self.vendors, seq_num=self.custom_seq)
            if err:
                return f"Could not parse custom invoice: {err}"
            return await self._run_invoice(room_id, inv, vendor)

        return self._help_text()

    def _reply_mentions(self, tools, msg: PlatformMessage) -> list[str]:
        """Band requires >=1 @mention on every send_message; prefer the sender or first room handle."""
        participants = getattr(tools, "participants", None) or []
        for p in participants:
            if p.get("id") == msg.sender_id and p.get("handle"):
                return [p["handle"]]
        if hasattr(tools, "available_mention_handles"):
            handles = list(tools.available_mention_handles() or [])
            if handles:
                return [handles[0]]
        return [msg.sender_id] if msg.sender_id else []

    async def on_message(
        self,
        msg: PlatformMessage,
        tools,
        history: list,
        participants_msg: str | None,
        contacts_msg: str | None,
        *,
        is_session_bootstrap: bool,
        room_id: str,
    ) -> None:
        if msg.sender_id == tools.agent_id:
            await tools.no_reply("Ignoring own message.")
            return

        mentions = self._reply_mentions(tools, msg)
        try:
            reply = await self.handle_command(msg.content, room_id, msg.sender_name or "Band User")
            await tools.send_message(reply, mentions=mentions)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Error handling Band room message")
            await tools.send_message(f"AP Agent encountered an error: {exc}", mentions=mentions)


def build_band_agent(adapter: APBandAdapter | None = None) -> Agent:
    """Create the Band Agent from agent_config.yaml or BAND_AGENT_ID / BAND_API_KEY env vars."""
    adapter = adapter or APBandAdapter()
    agent_id = os.getenv("BAND_AGENT_ID", "").strip()
    api_key = os.getenv("BAND_API_KEY", "").strip()
    ws_url = os.getenv("BAND_WS_URL", "").strip() or None
    rest_url = os.getenv("BAND_REST_URL", "").strip() or None

    if agent_id and api_key:
        return Agent.create(
            adapter=adapter,
            agent_id=agent_id,
            api_key=api_key,
            ws_url=ws_url,
            rest_url=rest_url,
        )
    if os.path.exists(DEFAULT_CONFIG_PATH):
        return Agent.from_config("ap_agent", adapter=adapter, config_path=DEFAULT_CONFIG_PATH)
    raise RuntimeError(
        "Band credentials not found. Set BAND_AGENT_ID and BAND_API_KEY in .env, "
        "or copy agent_config.example.yaml to agent_config.yaml with your Band agent credentials."
    )


async def main():
    band_agent = build_band_agent()
    logger.info("Connecting AP Exception Agent to Band (bank=%s)...", memory.current_bank())
    await band_agent.run()


if __name__ == "__main__":
    asyncio.run(main())


"""FastAPI application for AdvocateCall (Twilio Voice AI Hackathon Track 1)."""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any
import uuid
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from domain import db
from domain.negotiator import AdvocateNegotiator, redact_pii
from domain.presets import PRESET_SCENARIOS
from domain.rag_policy import PolicyRAG, extract_text_from_pdf, parse_clauses
from voice_core.barge_in import SpokenPrefixTracker
from voice_core.relay_ws import send_relay_end, send_relay_text
from voice_core.security import verify_twilio_signature
from voice_core.twilio_client import TwilioService
from voice_core.twiml import build_conversation_relay_twiml, build_direct_client_twiml
from voice_core.voice_sdk_token import create_voice_sdk_token

load_dotenv()


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


class ConnectionHub:
    """Broadcasts live case events to UI viewers and tracks active ConversationRelay sockets."""

    def __init__(self) -> None:
        self.ui_clients: dict[str, set[WebSocket]] = {}
        self.relays: dict[str, tuple[WebSocket, SpokenPrefixTracker]] = {}

    async def connect_ui(self, case_id: str, ws: WebSocket) -> None:
        await ws.accept()
        self.ui_clients.setdefault(case_id, set()).add(ws)

    def disconnect_ui(self, case_id: str, ws: WebSocket) -> None:
        if case_id in self.ui_clients:
            self.ui_clients[case_id].discard(ws)

    async def broadcast(self, case_id: str, payload: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        for ws in list(self.ui_clients.get(case_id, set())):
            try:
                await ws.send_text(json.dumps(payload))
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect_ui(case_id, ws)


hub = ConnectionHub()
negotiator = AdvocateNegotiator()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    if not db.list_cases():
        for idx, preset in enumerate(PRESET_SCENARIOS, start=1):
            clauses = parse_clauses(preset["policy_text"])
            db.create_case(
                {
                    "case_id": f"CASE-{idx:03d}",
                    "title": preset["title"],
                    "provider": preset["provider"],
                    "category": preset["category"],
                    "goal": preset["goal"],
                    "target_amount": preset["target_amount"],
                    "caller_phone": "",
                    "policy_title": preset["policy_title"],
                    "status": "ready",
                    "created_at": _now_iso(),
                },
                clauses,
            )
    yield


app = FastAPI(title="AdvocateCall API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class CreateCaseRequest(BaseModel):
    preset_id: str | None = None
    title: str = Field(default="")
    provider: str = Field(default="")
    category: str = Field(default="Billing Dispute")
    goal: str = Field(default="")
    target_amount: float = Field(default=50.0, ge=1.0)
    caller_phone: str = Field(default="")
    policy_title: str = Field(default="Service Agreement")
    policy_text: str = Field(default="")


class SteerRequest(BaseModel):
    instruction: str = Field(min_length=2, max_length=400)


class ApprovalRequest(BaseModel):
    pin: str = Field(min_length=4, max_length=6)
    recipient_phone: str = Field(default="")


class VaultQueryRequest(BaseModel):
    case_id: str
    query: str


@app.get("/api/health")
def health() -> dict[str, Any]:
    twilio_svc = TwilioService()
    public_base = os.getenv("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")
    tunnel_ready = not (
        public_base.startswith("http://localhost")
        or public_base.startswith("http://127.0.0.1")
    )
    return {
        "ok": True,
        "twilio_configured": twilio_svc.is_configured,
        "public_tunnel_ready": tunnel_ready,
        "llm_provider": os.getenv("LLM_PROVIDER", "mock"),
        "llm_model": os.getenv("LLM_MODEL", "gemini-2.5-flash"),
        "llm_key_configured": bool(os.getenv("LLM_API_KEY", "").strip()),
        "public_base_url": public_base,
    }


@app.get("/api/llm/test")
async def test_llm_connection() -> dict[str, Any]:
    """Quick 1-turn probe to verify configured LLM provider/model/key."""
    cases = db.list_cases()
    sample_case = db.get_case(cases[0]["case_id"]) if cases else {
        "title": "Test Dispute",
        "provider": "Apex Fiber",
        "goal": "Waive $45 late fee",
        "target_amount": 45.0,
        "clauses": [],
    }
    res = await negotiator.generate_turn(
        sample_case,  # type: ignore[arg-type]
        "Sorry, the 45 dollar late fee is non-refundable.",
        history=[],
        steers=[],
    )
    return {
        "llm_used": res.llm_used,
        "fallback_reason": res.fallback_reason,
        "reply_text": res.reply_text,
    }


@app.get("/api/presets")
def get_presets() -> list[dict[str, Any]]:
    return PRESET_SCENARIOS


@app.get("/api/cases")
def get_cases() -> list[dict[str, Any]]:
    return db.list_cases()


@app.post("/api/cases")
def create_case(req: CreateCaseRequest) -> dict[str, Any]:
    preset = next((p for p in PRESET_SCENARIOS if p["id"] == req.preset_id), None) if req.preset_id else None
    title = req.title or (preset["title"] if preset else "Custom Billing Dispute")
    provider = req.provider or (preset["provider"] if preset else "Service Provider")
    category = req.category or (preset["category"] if preset else "Billing Dispute")
    goal = req.goal or (preset["goal"] if preset else "Negotiate fee waiver")
    target_amount = req.target_amount if not preset else float(preset["target_amount"])
    policy_title = req.policy_title if req.policy_text else (preset["policy_title"] if preset else req.policy_title)
    policy_text = req.policy_text or (preset["policy_text"] if preset else "")

    clauses = parse_clauses(policy_text)
    case_id = f"CASE-{uuid.uuid4().hex[:6].upper()}"
    return db.create_case(
        {
            "case_id": case_id,
            "title": title,
            "provider": provider,
            "category": category,
            "goal": goal,
            "target_amount": target_amount,
            "caller_phone": req.caller_phone,
            "policy_title": policy_title,
            "status": "ready",
            "created_at": _now_iso(),
        },
        clauses,
    )


@app.get("/api/cases/{case_id}")
def get_case_detail(case_id: str) -> dict[str, Any]:
    case = db.get_case(case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    return case


@app.post("/api/cases/{case_id}/dispatch")
async def dispatch_call(case_id: str, to_number: str = "") -> dict[str, Any]:
    case = db.get_case(case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    twilio_svc = TwilioService()
    target = to_number or case.get("caller_phone", "")
    res = twilio_svc.place_outbound_call(target, case_id)
    db.update_case_fields(case_id, status="in_call", call_sid=res["call_sid"])
    ev = db.append_event(
        case_id,
        "system",
        "dispatch",
        f"Outbound call dispatched ({res['mode']}): {res['call_sid']}",
        _now_iso(),
    )
    await hub.broadcast(case_id, {"type": "event", "event": ev, "status": "in_call"})
    return res


async def _execute_approval(case_id: str, recipient_phone: str = "") -> dict[str, Any]:
    """Shared settlement approval helper used by both UI PIN submit and live DTMF keypad."""
    case = db.get_case(case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    amount = case.get("proposed_amount") or case["target_amount"]
    summary = case.get("proposed_summary") or f"Approved ${amount:.2f} settlement for {case['provider']}"
    db.update_case_fields(case_id, settlement_status="approved", status="settled")

    twilio_svc = TwilioService()
    sms_body = f"AdvocateCall Receipt [{case_id}]: {summary}. Ref: AC-{uuid.uuid4().hex[:6].upper()}."
    sms = twilio_svc.send_sms(recipient_phone or case.get("caller_phone", ""), sms_body)
    receipt = db.add_sms_receipt(case_id, sms, _now_iso())
    ev = db.append_event(
        case_id,
        "guard",
        "settlement_approved",
        f"PIN verified. Settlement approved (${amount:.2f}). SMS {receipt['status']} ({receipt['sid']}).",
        _now_iso(),
    )
    await hub.broadcast(
        case_id,
        {
            "type": "settlement_update",
            "settlement_status": "approved",
            "status": "settled",
            "receipt": receipt,
            "event": ev,
        },
    )

    relay_entry = hub.relays.get(case_id)
    if relay_entry:
        relay_ws, tracker = relay_entry
        spoken_confirm = (
            f"Account holder PIN verified. The ${amount:.2f} settlement is now approved and a confirmation receipt has been logged. "
            "Thank you for resolving this today."
        )
        tracker.start_utterance(spoken_confirm)
        ai_ev = db.append_event(case_id, "agent", "speech", spoken_confirm, _now_iso())
        await hub.broadcast(case_id, {"type": "event", "event": ai_ev})
        try:
            await send_relay_text(relay_ws, spoken_confirm, last=True)
        except Exception:
            pass

    return receipt


@app.post("/api/cases/{case_id}/steer")
async def send_steer(case_id: str, req: SteerRequest) -> dict[str, Any]:
    case = db.get_case(case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    sanitized, _ = redact_pii(req.instruction)
    queue = db.enqueue_steer(case_id, sanitized)
    ev = db.append_event(case_id, "operator", "steer", f"Queued steer: {sanitized}", _now_iso())
    await hub.broadcast(case_id, {"type": "event", "event": ev, "steer_queue": queue})

    # If a live call is currently connected, deliver the steer immediately instead of waiting for next rep turn
    relay_entry = hub.relays.get(case_id)
    if relay_entry:
        relay_ws, tracker = relay_entry
        steers = db.pop_all_steers(case_id)
        if steers:
            if tracker.is_speaking:
                tracker.finish_utterance()
            result = await negotiator.generate_turn(
                case,
                "(Operator sent a live instruction while the line is open — speak it cleanly to the representative now.)",
                tracker.history_prefixes,
                steers,
            )
            tracker.start_utterance(result.reply_text)
            ai_ev = db.append_event(
                case_id,
                "agent",
                "speech",
                result.reply_text,
                _now_iso(),
                cited_sections=[c.section for c in result.cited_clauses],
            )
            await hub.broadcast(case_id, {"type": "event", "event": ai_ev})
            try:
                await send_relay_text(relay_ws, result.reply_text, last=True)
            except Exception:
                pass
            return {"ok": True, "steer_queue": [], "dispatched_live": True}

    return {"ok": True, "steer_queue": queue, "dispatched_live": False}


@app.post("/api/cases/{case_id}/approve")
async def approve_settlement(case_id: str, req: ApprovalRequest) -> dict[str, Any]:
    expected_pin = os.getenv("SETTLEMENT_PIN", "4829")
    if req.pin != expected_pin:
        raise HTTPException(status_code=403, detail="Invalid 4-digit settlement authorization PIN")
    receipt = await _execute_approval(case_id, req.recipient_phone)
    return {"ok": True, "receipt": receipt}


@app.post("/api/cases/{case_id}/reject")
async def reject_settlement(case_id: str) -> dict[str, Any]:
    case = db.get_case(case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    db.update_case_fields(case_id, settlement_status="rejected")
    ev = db.append_event(
        case_id,
        "guard",
        "settlement_rejected",
        "Proposed settlement rejected by operator. Agent will continue negotiating.",
        _now_iso(),
    )
    await hub.broadcast(case_id, {"type": "settlement_update", "settlement_status": "rejected", "event": ev})
    return {"ok": True}


@app.post("/api/cases/{case_id}/takeover")
async def takeover_call(case_id: str) -> dict[str, Any]:
    case = db.get_case(case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    twilio_svc = TwilioService()
    res = twilio_svc.redirect_call_to_browser(case.get("call_sid") or "SIM-LIVE", "advocate-operator")
    ev = db.append_event(
        case_id,
        "operator",
        "takeover",
        f"Human operator took over call via Voice SDK ({res['status']}).",
        _now_iso(),
    )
    await hub.broadcast(case_id, {"type": "event", "event": ev})
    return res


@app.post("/api/vault/upload")
async def upload_policy(
    case_id: str = Form(...),
    policy_title: str = Form(...),
    policy_text: str = Form(default=""),
    file: UploadFile | None = File(default=None),
) -> dict[str, Any]:
    case = db.get_case(case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    raw_text = policy_text.strip()
    if file is not None:
        raw_bytes = await file.read()
        if file.filename and file.filename.lower().endswith(".pdf"):
            raw_text = extract_text_from_pdf(raw_bytes)
        else:
            raw_text = raw_bytes.decode("utf-8", errors="ignore")

    clauses = parse_clauses(raw_text)
    if not clauses:
        raise HTTPException(status_code=400, detail="No clauses could be extracted from document")

    db.replace_clauses(case_id, policy_title, clauses)
    return {"ok": True, "clauses": clauses}


@app.post("/api/vault/query")
def query_vault(req: VaultQueryRequest) -> dict[str, Any]:
    case = db.get_case(req.case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    rag = PolicyRAG(case.get("clauses", []))
    hits = rag.retrieve(req.query, top_k=3)
    return {
        "matches": [
            {
                "clause_id": h.clause_id,
                "section": h.section,
                "title": h.title,
                "text": h.text,
                "score": h.score,
            }
            for h in hits
        ]
    }


@app.get("/api/ledger")
def get_ledger() -> dict[str, Any]:
    return {"cases": db.list_cases(), "receipts": db.list_all_receipts()}


@app.get("/api/twilio/token")
def get_twilio_token(identity: str = "judge-browser") -> dict[str, str | bool]:
    return create_voice_sdk_token(identity)


def _render_relay_twiml(case_id: str) -> Response:
    case = db.get_case(case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    public_base = os.getenv("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")
    ws_base = public_base.replace("https://", "wss://").replace("http://", "ws://")
    ws_url = f"{ws_base}/ws/relay/{case_id}"
    greeting = f"Hello, I am calling on behalf of the account holder regarding {case['title']}."
    xml = build_conversation_relay_twiml(ws_url, greeting)
    return Response(content=xml, media_type="application/xml")


@app.post("/twiml/voice/{case_id}", dependencies=[Depends(verify_twilio_signature)])
def twiml_voice(case_id: str) -> Response:
    return _render_relay_twiml(case_id)


@app.post("/twiml/browser", dependencies=[Depends(verify_twilio_signature)])
@app.post("/twiml/inbound", dependencies=[Depends(verify_twilio_signature)])
async def twiml_browser(request: Request) -> Response:
    """Single TwiML App / Inbound PSTN endpoint (reads caseId from form params or uses latest case)."""
    form = await request.form()
    case_id = str(form.get("caseId") or "").strip()
    if not case_id:
        cases = db.list_cases()
        if not cases:
            raise HTTPException(status_code=404, detail="No active cases found")
        case_id = cases[0]["case_id"]
    return _render_relay_twiml(case_id)


@app.post("/twiml/takeover", dependencies=[Depends(verify_twilio_signature)])
def twiml_takeover(identity: str = "advocate-operator") -> Response:
    caller_id = os.getenv("TWILIO_PHONE_NUMBER", "+10000000000")
    xml = build_direct_client_twiml(identity, caller_id)
    return Response(content=xml, media_type="application/xml")


@app.websocket("/ws/ui/{case_id}")
async def ui_socket(websocket: WebSocket, case_id: str) -> None:
    await hub.connect_ui(case_id, websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        hub.disconnect_ui(case_id, websocket)


@app.websocket("/ws/relay/{case_id}")
async def conversation_relay_ws(websocket: WebSocket, case_id: str) -> None:
    """Handles both live Twilio ConversationRelay WebSocket sessions and local browser simulations."""
    await websocket.accept()
    tracker = SpokenPrefixTracker()
    hub.relays[case_id] = (websocket, tracker)
    dtmf_buffer: list[str] = []

    try:
        while True:
            raw = await websocket.receive_text()
            msg = json.loads(raw)
            ev_type = msg.get("type", "")
            case = db.get_case(case_id)
            if not case:
                await send_relay_end(websocket, {"error": "case_not_found"})
                break

            if ev_type == "setup":
                call_sid = msg.get("callSid") or f"WS-{uuid.uuid4().hex[:8].upper()}"
                db.update_case_fields(case_id, status="in_call", call_sid=call_sid)
                ev = db.append_event(case_id, "system", "setup", f"Relay stream connected ({call_sid})", _now_iso())
                await hub.broadcast(case_id, {"type": "event", "event": ev, "status": "in_call"})

            elif ev_type == "interrupt":
                heard_prefix = tracker.handle_interrupt(msg.get("utteranceUntilInterrupt"))
                ev = db.append_event(
                    case_id,
                    "system",
                    "barge_in",
                    f"Caller interrupted. Truncated assistant memory to spoken prefix: \"{heard_prefix}\"",
                    _now_iso(),
                )
                await hub.broadcast(case_id, {"type": "event", "event": ev})

            elif ev_type == "dtmf":
                digit = str(msg.get("digit", ""))
                ev = db.append_event(case_id, "rep", "dtmf", f"Keypad DTMF received: [{digit}]", _now_iso())
                await hub.broadcast(case_id, {"type": "event", "event": ev})

                if digit == "*":
                    dtmf_buffer.clear()
                    continue

                if digit.isdigit():
                    dtmf_buffer.append(digit)
                    if len(dtmf_buffer) > 8:
                        dtmf_buffer = dtmf_buffer[-8:]

                expected_pin = os.getenv("SETTLEMENT_PIN", "4829")
                recent_digits = "".join(dtmf_buffer[-len(expected_pin):])
                if expected_pin and recent_digits == expected_pin:
                    dtmf_buffer.clear()
                    if case.get("settlement_status") == "approved":
                        msg_done = "Settlement has already been approved by PIN."
                        await send_relay_text(websocket, msg_done, last=True)
                    else:
                        await _execute_approval(case_id)
                elif digit == "0" and not dtmf_buffer[:-1]:
                    reply = "Transferring this session to the account holder now."
                    await send_relay_text(websocket, reply, last=True)

            elif ev_type == "prompt":
                rep_text = msg.get("voicePrompt", "").strip()
                if not rep_text:
                    continue

                if tracker.is_speaking:
                    tracker.finish_utterance()

                sanitized_rep, had_pii = redact_pii(rep_text)
                rep_ev = db.append_event(case_id, "rep", "speech", sanitized_rep, _now_iso())
                await hub.broadcast(case_id, {"type": "event", "event": rep_ev})

                if had_pii:
                    pii_ev = db.append_event(
                        case_id,
                        "guard",
                        "pii_redacted",
                        "Sensitive payment/account digits masked before storage.",
                        _now_iso(),
                    )
                    await hub.broadcast(case_id, {"type": "event", "event": pii_ev})

                steers = db.pop_all_steers(case_id)
                result = await negotiator.generate_turn(case, sanitized_rep, tracker.history_prefixes, steers)
                tracker.start_utterance(result.reply_text)

                if result.fallback_reason:
                    fb_ev = db.append_event(
                        case_id,
                        "system",
                        "llm_fallback",
                        f"LLM fallback to local RAG ({result.fallback_reason})",
                        _now_iso(),
                    )
                    await hub.broadcast(case_id, {"type": "event", "event": fb_ev})

                cited_secs = [c.section for c in result.cited_clauses]
                if cited_secs:
                    rag_ev = db.append_event(
                        case_id,
                        "rag",
                        "citation",
                        f"Retrieved policy evidence: {', '.join(cited_secs)}",
                        _now_iso(),
                        cited_sections=cited_secs,
                    )
                    await hub.broadcast(
                        case_id,
                        {"type": "rag_citation", "sections": cited_secs, "event": rag_ev},
                    )

                if result.detected_offer is not None:
                    summary = f"Provider offered ${result.detected_offer:.2f} settlement"
                    db.update_case_fields(
                        case_id,
                        proposed_amount=result.detected_offer,
                        proposed_summary=summary,
                        settlement_status="pending",
                    )
                    guard_ev = db.append_event(
                        case_id,
                        "guard",
                        "settlement_locked",
                        f"Settlement proposal (${result.detected_offer:.2f}) locked — awaiting 4-digit PIN approval.",
                        _now_iso(),
                    )
                    await hub.broadcast(
                        case_id,
                        {
                            "type": "settlement_update",
                            "settlement_status": "pending",
                            "proposed_amount": result.detected_offer,
                            "proposed_summary": summary,
                            "event": guard_ev,
                        },
                    )

                ai_ev = db.append_event(
                    case_id,
                    "agent",
                    "speech",
                    result.reply_text,
                    _now_iso(),
                    cited_sections=cited_secs,
                )
                await hub.broadcast(case_id, {"type": "event", "event": ai_ev})
                await send_relay_text(websocket, result.reply_text, last=True)

            elif ev_type == "hangup":
                if tracker.is_speaking:
                    tracker.finish_utterance()
                db.update_case_fields(case_id, status="completed")
                ev = db.append_event(case_id, "system", "hangup", "Call ended cleanly.", _now_iso())
                await hub.broadcast(case_id, {"type": "event", "event": ev, "status": "completed"})
                await send_relay_end(websocket)
                break

    except WebSocketDisconnect:
        pass
    finally:
        if hub.relays.get(case_id, (None, None))[0] is websocket:
            hub.relays.pop(case_id, None)


# Serve compiled React frontend when built (used in Docker / Render / single-port cloud deploys)
FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str) -> FileResponse:
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")

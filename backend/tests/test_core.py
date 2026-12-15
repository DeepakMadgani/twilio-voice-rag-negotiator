"""Unit tests for AdvocateCall voice_core and RAG/guardrail modules."""

from pathlib import Path
from fastapi.testclient import TestClient
import pytest
from twilio.request_validator import RequestValidator

from domain import db
from domain.negotiator import detect_settlement_offer, redact_pii, verify_rag_grounding
from domain.presets import PRESET_SCENARIOS
from domain.rag_policy import PolicyRAG, parse_clauses
from main import app
from voice_core.barge_in import SpokenPrefixTracker
from voice_core.twiml import build_conversation_relay_twiml


@pytest.fixture()
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    test_db = tmp_path / "test_advocate.db"
    monkeypatch.setattr(db, "DB_PATH", test_db)
    return test_db


def test_barge_in_truncates_to_spoken_prefix() -> None:
    tracker = SpokenPrefixTracker()
    tracker.start_utterance(
        "Under Section 4.2, outages exceeding 24 hours qualify for a $20 credit, and Section 6.4 allows waiving the late fee."
    )
    heard = tracker.handle_interrupt("Under Section 4.2, outages exceeding 24 hours")
    assert heard == "Under Section 4.2, outages exceeding 24 hours"
    assert tracker.is_speaking is False
    assert tracker.history_prefixes[-1].endswith("[interrupted]")


def test_rag_retrieves_exact_outage_section() -> None:
    clauses = parse_clauses(PRESET_SCENARIOS[0]["policy_text"])
    rag = PolicyRAG(clauses)

    assert rag.retrieve("our policy does not cover broadband outage credits", top_k=2)[0].section == "§4.2"
    assert rag.retrieve("the 45 dollar late fee is non-refundable", top_k=2)[0].section == "§2.1"
    assert rag.retrieve("we need supervisor approval for retention goodwill", top_k=2)[0].section == "§6.4"
    assert rag.retrieve("what about cancellation penalty on billing errors", top_k=2)[0].section == "§8.1"


def test_rag_grounding_verifier_rejects_hallucinated_section() -> None:
    clauses = parse_clauses(PRESET_SCENARIOS[0]["policy_text"])
    assert verify_rag_grounding("Under Section 2.1, late fees can be waived.", clauses) is True
    assert verify_rag_grounding("Under Section 9.9, you owe me money.", clauses) is False


def test_pii_redaction_masks_card_and_otp() -> None:
    masked, changed = redact_pii("My card is 4532 1122 3344 9876 and OTP is 4921")
    assert changed is True
    assert "4532" not in masked
    assert "9876" in masked
    assert "4921" not in masked


def test_settlement_offer_detection() -> None:
    assert detect_settlement_offer("I can offer a $25 courtesy credit instead.") == 25.0
    assert detect_settlement_offer("What if I offer a onetime 25 dollars contest fee credit instead?") == 25.0
    assert detect_settlement_offer("Sorry. The $45 late fee is not refundable.") is None
    assert detect_settlement_offer("We cannot waive the $45 late fee.") is None
    assert detect_settlement_offer("Sorry, we cannot do anything.") is None


@pytest.mark.asyncio
async def test_other_policy_request_surfaces_uncited_clause(monkeypatch: pytest.MonkeyPatch) -> None:
    from domain.negotiator import AdvocateNegotiator

    monkeypatch.setenv("LLM_PROVIDER", "mock")
    clauses = parse_clauses(PRESET_SCENARIOS[0]["policy_text"])
    case = {
        "title": PRESET_SCENARIOS[0]["title"],
        "provider": PRESET_SCENARIOS[0]["provider"],
        "goal": PRESET_SCENARIOS[0]["goal"],
        "target_amount": PRESET_SCENARIOS[0]["target_amount"],
        "clauses": clauses,
    }
    neg = AdvocateNegotiator()
    res = await neg.generate_turn(
        case,
        "I am asking, can you say any other policy that we have?",
        history=["Under §2.1 ...", "Under §4.2 ..."],
        steers=[],
    )
    assert res.cited_clauses
    assert res.cited_clauses[0].section in {"§6.4", "§8.1"}


@pytest.mark.asyncio
async def test_casual_speech_does_not_force_rag_citation(monkeypatch: pytest.MonkeyPatch) -> None:
    from domain.negotiator import AdvocateNegotiator

    monkeypatch.setenv("LLM_PROVIDER", "mock")
    clauses = parse_clauses(PRESET_SCENARIOS[0]["policy_text"])
    case = {
        "title": PRESET_SCENARIOS[0]["title"],
        "provider": PRESET_SCENARIOS[0]["provider"],
        "goal": PRESET_SCENARIOS[0]["goal"],
        "target_amount": PRESET_SCENARIOS[0]["target_amount"],
        "clauses": clauses,
    }
    neg = AdvocateNegotiator()
    res = await neg.generate_turn(
        case,
        "Can you say the person name to whom I am talking to?",
        history=[],
        steers=[],
    )
    assert res.cited_clauses == []
    assert "AdvocateCall" in res.reply_text


def test_all_three_preset_cases_seeded_on_startup(isolated_db: Path) -> None:
    with TestClient(app) as client:
        res = client.get("/api/cases")
        assert res.status_code == 200
        ids = {c["case_id"] for c in res.json()}
        assert {"CASE-001", "CASE-002", "CASE-003"}.issubset(ids)


def test_structured_llm_json_parsing_handles_offers_and_citations() -> None:
    from domain.negotiator import AdvocateNegotiator

    clauses = parse_clauses(PRESET_SCENARIOS[0]["policy_text"])
    neg = AdvocateNegotiator()

    refusal = neg._parse_llm_decision(
        '{"reply": "Under Section 2.1, late fees can be waived once a year.", "cited_sections": ["§2.1"], "offer_proposed": false, "offer_amount": null}',
        clauses,
        [],
    )
    assert refusal is not None
    assert refusal["offer_amount"] is None
    assert [c.section for c in refusal["cited_clauses"]] == ["§2.1"]

    offer = neg._parse_llm_decision(
        '```json\n{"reply": "I will send that $55 credit for PIN approval.", "cited_sections": [], "offer_proposed": true, "offer_amount": 55}\n```',
        clauses,
        [],
    )
    assert offer is not None
    assert offer["offer_amount"] == 55.0
    assert offer["cited_clauses"] == []


def test_twiml_contains_conversation_relay() -> None:
    xml = build_conversation_relay_twiml("wss://example.ngrok.app/ws/relay/CASE-1", "Hello there")
    assert "<ConversationRelay" in xml
    assert 'dtmfDetection="true"' in xml
    assert 'interruptible="true"' in xml


def test_twiml_browser_routes_case_id_from_form(isolated_db: Path) -> None:
    with TestClient(app) as client:
        res = client.post("/twiml/browser", data={"caseId": "CASE-001"})
        assert res.status_code == 200
        assert "/ws/relay/CASE-001" in res.text
        assert "<ConversationRelay" in res.text

        inbound = client.post("/twiml/inbound", data={"CallSid": "CA123"})
        assert inbound.status_code == 200
        assert "<ConversationRelay" in inbound.text


def test_case_lifecycle_rag_probe_and_pin_guard(isolated_db: Path) -> None:
    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["ok"] is True

        created = client.post("/api/cases", json={"preset_id": "preset-isp-late-fee"})
        assert created.status_code == 200
        case_id = created.json()["case_id"]

        probe = client.post(
            "/api/vault/query",
            json={"case_id": case_id, "query": "broadband outage exceeds 24 hours"},
        )
        assert probe.status_code == 200
        assert probe.json()["matches"][0]["section"] == "§4.2"

        bad_pin = client.post(f"/api/cases/{case_id}/approve", json={"pin": "0000", "recipient_phone": ""})
        assert bad_pin.status_code == 403

        good_pin = client.post(f"/api/cases/{case_id}/approve", json={"pin": "4829", "recipient_phone": ""})
        assert good_pin.status_code == 200
        assert good_pin.json()["receipt"]["status"] == "delivered-simulated"


def test_dtmf_pin_sequence_approves_settlement_over_relay_ws(isolated_db: Path) -> None:
    with TestClient(app) as client:
        created = client.post("/api/cases", json={"preset_id": "preset-isp-late-fee"})
        case_id = created.json()["case_id"]

        with client.websocket_connect(f"/ws/relay/{case_id}") as ws:
            ws.send_text('{"type": "setup", "callSid": "CA-DTMF-TEST"}')
            for d in ("4", "8", "2", "9"):
                ws.send_text(f'{{"type": "dtmf", "digit": "{d}"}}')
            reply = ws.receive_json()
            assert reply["type"] == "text"
            assert "PIN verified" in reply["token"]

        updated = client.get(f"/api/cases/{case_id}").json()
        assert updated["settlement_status"] == "approved"
        assert updated["status"] == "settled"
        assert len(updated["sms_receipts"]) == 1


def test_twilio_signature_respects_forwarded_https_proto(
    isolated_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = "test_auth_token_1234567890"
    monkeypatch.setenv("TWILIO_VALIDATE_SIGNATURE", "true")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", token)

    public_url = "https://testserver/twiml/browser"
    params = {"caseId": "CASE-001"}
    sig = RequestValidator(token).compute_signature(public_url, params)

    with TestClient(app) as client:
        res = client.post(
            "/twiml/browser",
            data=params,
            headers={"X-Twilio-Signature": sig, "X-Forwarded-Proto": "https"},
        )
        assert res.status_code == 200
        assert "<ConversationRelay" in res.text




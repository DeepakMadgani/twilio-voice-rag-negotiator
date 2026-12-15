"""Twilio REST client wrapper for outbound calls, call takeover, and SMS receipts."""

import os
import uuid
from twilio.base.exceptions import TwilioRestException
from twilio.rest import Client


class TwilioService:
    """Wraps Twilio REST operations with clean local simulation fallback when unconfigured."""

    def __init__(self) -> None:
        self.account_sid = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
        self.auth_token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
        self.from_number = os.getenv("TWILIO_PHONE_NUMBER", "").strip()
        self.public_base_url = os.getenv("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")

    @property
    def is_configured(self) -> bool:
        return bool(self.account_sid and self.auth_token and self.from_number)

    def _client(self) -> Client:
        return Client(self.account_sid, self.auth_token)

    def place_outbound_call(self, to_number: str, case_id: str) -> dict[str, str]:
        """Initiate an outbound Twilio call routed to ConversationRelay TwiML."""
        twiml_url = f"{self.public_base_url}/twiml/voice/{case_id}"
        if not self.is_configured:
            return {
                "mode": "simulated",
                "call_sid": f"SIM-CALL-{uuid.uuid4().hex[:10].upper()}",
                "status": "queued-simulated",
                "twiml_url": twiml_url,
            }

        call = self._client().calls.create(to=to_number, from_=self.from_number, url=twiml_url)
        return {
            "mode": "live",
            "call_sid": call.sid,
            "status": call.status,
            "twiml_url": twiml_url,
        }

    def redirect_call_to_browser(self, call_sid: str, client_identity: str = "advocate-operator") -> dict[str, str]:
        """Transfer an active Twilio call leg to the human operator's Voice SDK browser."""
        if not self.is_configured or call_sid.startswith("SIM-"):
            return {
                "mode": "simulated",
                "call_sid": call_sid,
                "status": "transferred-to-browser-simulated",
                "target": client_identity,
            }

        takeover_url = f"{self.public_base_url}/twiml/takeover?identity={client_identity}"
        updated = self._client().calls(call_sid).update(url=takeover_url, method="POST")
        return {
            "mode": "live",
            "call_sid": updated.sid,
            "status": "transferred-to-browser",
            "target": client_identity,
        }

    def send_sms(self, to_number: str, body: str) -> dict[str, str]:
        """Send an SMS receipt or confirmation summary via Twilio."""
        if not self.is_configured or not to_number.strip():
            return {
                "mode": "simulated",
                "sid": f"SIM-SMS-{uuid.uuid4().hex[:10].upper()}",
                "status": "delivered-simulated",
                "to": to_number or "demo-recipient",
                "body": body,
            }

        try:
            msg = self._client().messages.create(to=to_number, from_=self.from_number, body=body)
            return {
                "mode": "live",
                "sid": msg.sid,
                "status": msg.status,
                "to": to_number,
                "body": body,
            }
        except TwilioRestException as exc:
            # Graceful fallback when US A2P 10DLC registration or geo-permissions block live SMS
            return {
                "mode": "fallback",
                "sid": f"FALLBACK-SMS-{uuid.uuid4().hex[:10].upper()}",
                "status": f"logged-fallback (twilio-{exc.code})",
                "to": to_number,
                "body": body,
            }

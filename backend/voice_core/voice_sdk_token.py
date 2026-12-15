"""Twilio Voice JS SDK AccessToken generator for one-click browser calling."""

import os
from twilio.jwt.access_token import AccessToken
from twilio.jwt.access_token.grants import VoiceGrant


def create_voice_sdk_token(identity: str = "judge-browser") -> dict[str, str | bool]:
    """Generate a Twilio Voice AccessToken if credentials are configured."""
    account_sid = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
    api_key = os.getenv("TWILIO_API_KEY", "").strip()
    api_secret = os.getenv("TWILIO_API_SECRET", "").strip()
    twiml_app_sid = os.getenv("TWILIO_TWIML_APP_SID", "").strip()

    if not all([account_sid, api_key, api_secret, twiml_app_sid]):
        return {
            "configured": False,
            "identity": identity,
            "token": "",
            "reason": "Set TWILIO_ACCOUNT_SID, TWILIO_API_KEY, TWILIO_API_SECRET, and TWILIO_TWIML_APP_SID in .env to enable live browser Voice SDK calls.",
        }

    token = AccessToken(account_sid, api_key, api_secret, identity=identity, ttl=3600)
    grant = VoiceGrant(outgoing_application_sid=twiml_app_sid, incoming_allow=True)
    token.add_grant(grant)

    return {
        "configured": True,
        "identity": identity,
        "token": token.to_jwt(),
        "reason": "",
    }

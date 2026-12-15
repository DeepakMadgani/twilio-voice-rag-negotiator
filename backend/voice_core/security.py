"""Twilio webhook signature validation utilities."""

import os
from fastapi import HTTPException, Request
from twilio.request_validator import RequestValidator


async def verify_twilio_signature(request: Request) -> None:
    """Validate X-Twilio-Signature unless explicitly disabled for local testing."""
    validate = os.getenv("TWILIO_VALIDATE_SIGNATURE", "false").lower() == "true"
    if not validate:
        return

    auth_token = os.getenv("TWILIO_AUTH_TOKEN", "")
    if not auth_token:
        raise HTTPException(status_code=500, detail="TWILIO_AUTH_TOKEN is not configured")

    signature = request.headers.get("X-Twilio-Signature", "")
    if not signature:
        raise HTTPException(status_code=403, detail="Missing X-Twilio-Signature header")

    validator = RequestValidator(auth_token)
    form = await request.form()
    params = {k: str(v) for k, v in form.items()}

    # Behind TLS-terminating proxies (Render/Railway/ngrok), internal request.url may show http:// or internal port
    url = str(request.url)
    forwarded_proto = request.headers.get("X-Forwarded-Proto", "").split(",")[0].strip().lower()
    if forwarded_proto == "https" and url.startswith("http://"):
        url = "https://" + url[len("http://"):]

    if validator.validate(url, params, signature):
        return

    public_base = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if public_base.startswith("https://"):
        canonical = f"{public_base}{request.url.path}"
        if request.url.query:
            canonical = f"{canonical}?{request.url.query}"
        if validator.validate(canonical, params, signature):
            return

    raise HTTPException(status_code=403, detail="Invalid Twilio signature")

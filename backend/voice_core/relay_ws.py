"""Twilio ConversationRelay WebSocket frame helpers."""

import json
from typing import Any
from fastapi import WebSocket


async def send_relay_text(websocket: WebSocket, token: str, last: bool = True) -> None:
    """Send a ConversationRelay text response frame."""
    await websocket.send_text(
        json.dumps(
            {
                "type": "text",
                "token": token,
                "last": last,
            }
        )
    )


async def send_relay_end(websocket: WebSocket, handoff_data: dict[str, Any] | None = None) -> None:
    """Close the ConversationRelay session cleanly."""
    payload: dict[str, Any] = {"type": "end"}
    if handoff_data:
        payload["handoffData"] = json.dumps(handoff_data)
    await websocket.send_text(json.dumps(payload))

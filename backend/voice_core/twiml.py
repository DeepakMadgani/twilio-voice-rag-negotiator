"""TwiML builders for Twilio ConversationRelay and Browser Voice SDK."""

from xml.sax.saxutils import escape


def build_conversation_relay_twiml(
    websocket_url: str,
    welcome_greeting: str,
    voice: str = "en-US-Journey-O",
    language: str = "en-US",
    dtmf_detection: bool = True,
    interruptible: bool = True,
) -> str:
    """Return TwiML connecting a call leg to a ConversationRelay WebSocket."""
    ws_escaped = escape(websocket_url, {'"': "&quot;"})
    greeting_escaped = escape(welcome_greeting, {'"': "&quot;"})
    dtmf_str = "true" if dtmf_detection else "false"
    int_str = "true" if interruptible else "false"

    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        "  <Connect>\n"
        f'    <ConversationRelay url="{ws_escaped}" '
        f'welcomeGreeting="{greeting_escaped}" '
        f'voice="{escape(voice)}" '
        f'language="{escape(language)}" '
        f'dtmfDetection="{dtmf_str}" '
        f'interruptible="{int_str}" />\n'
        "  </Connect>\n"
        "</Response>"
    )


def build_direct_client_twiml(client_identity: str, caller_id: str) -> str:
    """Return TwiML bridging an active call directly to a browser Voice SDK client."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        f'  <Dial callerId="{escape(caller_id)}">\n'
        f"    <Client>{escape(client_identity)}</Client>\n"
        "  </Dial>\n"
        "</Response>"
    )

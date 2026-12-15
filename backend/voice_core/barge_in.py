"""Spoken-prefix barge-in tracker for Twilio ConversationRelay.

When a caller interrupts an agent mid-sentence, Twilio sends an `interrupt` event
with `utteranceUntilInterrupt`. Truncating assistant history strictly to the
spoken prefix prevents the LLM from assuming the caller heard unspoken tokens.
"""

from dataclasses import dataclass, field


@dataclass
class SpokenPrefixTracker:
    """Tracks the current in-flight assistant utterance and handles interruptions."""

    in_flight_text: str = ""
    is_speaking: bool = False
    last_interrupt_prefix: str = ""
    history_prefixes: list[str] = field(default_factory=list)

    def start_utterance(self, full_text: str) -> None:
        """Record a newly queued assistant utterance."""
        self.in_flight_text = full_text.strip()
        self.is_speaking = True

    def finish_utterance(self) -> str:
        """Mark the current utterance as completely spoken without interruption."""
        spoken = self.in_flight_text
        if spoken:
            self.history_prefixes.append(spoken)
        self.in_flight_text = ""
        self.is_speaking = False
        return spoken

    def handle_interrupt(self, utterance_until_interrupt: str | None) -> str:
        """Truncate the in-flight response strictly to what the caller actually heard."""
        heard = (utterance_until_interrupt or "").strip()
        if not heard and self.in_flight_text:
            # Fallback if a simulator omits utteranceUntilInterrupt: keep first clause only
            words = self.in_flight_text.split()
            heard = " ".join(words[: max(1, len(words) // 2)])

        if heard and self.in_flight_text:
            idx = self.in_flight_text.lower().find(heard.lower())
            if idx != -1:
                heard = self.in_flight_text[: idx + len(heard)].strip()

        self.last_interrupt_prefix = heard
        if heard:
            self.history_prefixes.append(f"{heard} [interrupted]")
        self.in_flight_text = ""
        self.is_speaking = False
        return heard

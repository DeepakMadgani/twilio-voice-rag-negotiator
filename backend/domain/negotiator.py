"""Negotiation engine with PII redaction, RAG policy citation, steer injection, and settlement detection."""

import os
import re
from dataclasses import dataclass
from typing import Any
import httpx
from google import genai
from domain.rag_policy import PolicyClause, PolicyRAG


CARD_OR_ACCT_RE = re.compile(r"\b(?:\d[ -]*?){10,16}\b")
OTP_PIN_RE = re.compile(r"\b(otp|pin|cvv|code)\s*(?:is|:)?\s*(\d{3,6})\b", re.IGNORECASE)
OFFER_AMOUNT_RE = re.compile(r"\$\s*(\d+(?:\.\d{1,2})?)")
SECTION_CITE_RE = re.compile(r"(?:§\s*|Section\s+)(\d+(?:\.\d+)*)", re.IGNORECASE)


def verify_rag_grounding(reply_text: str, clauses: list[dict[str, str]]) -> bool:
    """Ensure any section number spoken by the LLM actually exists in the case's policy clauses."""
    valid_nums = {c["section"].lstrip("§").strip() for c in clauses}
    if not valid_nums:
        return True
    cited_nums = SECTION_CITE_RE.findall(reply_text)
    return all(num in valid_nums for num in cited_nums)


def redact_pii(text: str) -> tuple[str, bool]:
    """Redact payment card digits, long account numbers, and spoken OTP/PINs before DB logging."""
    changed = False

    def _mask_digits(match: re.Match[str]) -> str:
        nonlocal changed
        digits = re.sub(r"\D", "", match.group(0))
        if len(digits) >= 10:
            changed = True
            return f"[REDACTED-****{digits[-4:]}]"
        return match.group(0)

    cleaned = CARD_OR_ACCT_RE.sub(_mask_digits, text)

    def _mask_pin(match: re.Match[str]) -> str:
        nonlocal changed
        changed = True
        return f"{match.group(1)} [REDACTED-SECRET]"

    cleaned = OTP_PIN_RE.sub(_mask_pin, cleaned)
    return cleaned, changed


def detect_settlement_offer(rep_text: str) -> float | None:
    """Detect if the support representative proposed a concrete dollar credit/refund/waiver."""
    lower = rep_text.lower()
    offer_keywords = ("offer", "approve", "credit", "refund", "waive", "reimburse", "instead")
    if any(kw in lower for kw in offer_keywords):
        match = OFFER_AMOUNT_RE.search(rep_text)
        if match:
            return float(match.group(1))
    return None


@dataclass
class TurnResult:
    reply_text: str
    cited_clauses: list[PolicyClause]
    detected_offer: float | None
    pii_redacted: bool


class AdvocateNegotiator:
    """Generates voice-ready advocate replies grounded in RAG policy clauses and human steer."""

    def __init__(self) -> None:
        self.provider = os.getenv("LLM_PROVIDER", "mock").strip().lower()
        self.model = os.getenv("LLM_MODEL", "gemini-2.5-flash").strip()
        self.api_key = os.getenv("LLM_API_KEY", "").strip()

    async def generate_turn(
        self,
        case: dict[str, Any],
        rep_utterance: str,
        history: list[str],
        steers: list[str],
    ) -> TurnResult:
        sanitized_rep, pii_redacted = redact_pii(rep_utterance)
        all_clauses = case.get("clauses", [])
        rag = PolicyRAG(all_clauses)
        # Retrieve primarily from what the rep just said; fall back to goal only for generic prompts
        cited = rag.retrieve(sanitized_rep, top_k=2)
        if not cited or cited[0].score < 0.5:
            cited = rag.retrieve(f"{case['goal']} {sanitized_rep}", top_k=2)
        detected_offer = detect_settlement_offer(sanitized_rep)

        if self.provider != "mock" and self.api_key:
            try:
                reply = await self._call_llm(case, sanitized_rep, history, steers, cited, detected_offer)
                if reply and verify_rag_grounding(reply, all_clauses):
                    return TurnResult(
                        reply_text=reply,
                        cited_clauses=cited,
                        detected_offer=detected_offer,
                        pii_redacted=pii_redacted,
                    )
            except Exception:
                # Fall back cleanly so a live demo call never stalls on external provider error
                pass

        reply = self._local_rag_reply(case, sanitized_rep, history, steers, cited, detected_offer)
        return TurnResult(
            reply_text=reply,
            cited_clauses=cited,
            detected_offer=detected_offer,
            pii_redacted=pii_redacted,
        )

    async def _call_llm(
        self,
        case: dict[str, Any],
        rep_utterance: str,
        history: list[str],
        steers: list[str],
        cited: list[PolicyClause],
        detected_offer: float | None,
    ) -> str:
        clause_block = "\n".join(f"- {c.section} ({c.title}): {c.text}" for c in cited) or "No specific clause retrieved."
        steer_block = "\n".join(f"- HUMAN OPERATOR STEER: {s}" for s in steers) if steers else "None"
        hist_block = "\n".join(history[-6:])

        system_prompt = (
            "You are AdvocateCall, a calm, firm, polite consumer billing advocate speaking on a live phone call.\n"
            "Rules:\n"
            "1. Keep replies under 2 concise spoken sentences (natural for Twilio voice TTS, no markdown or bullet lists).\n"
            "2. Always cite the exact policy section number (e.g., Section 4.2) when countering pushback.\n"
            "3. Follow any HUMAN OPERATOR STEER instruction immediately.\n"
            "4. NEVER finalize or agree to a dollar settlement yourself—say you are submitting the offer for account-holder PIN approval."
        )
        user_prompt = (
            f"Provider: {case['provider']}\n"
            f"Dispute Goal: {case['goal']}\n"
            f"Target Amount: ${case['target_amount']:.2f}\n"
            f"Relevant Policy Clauses:\n{clause_block}\n"
            f"Steer Instructions:\n{steer_block}\n"
            f"Recent Spoken Context (truncated on interrupts):\n{hist_block}\n"
            f"Support Rep Just Said: {rep_utterance}\n"
            f"Detected Offer Amount: {detected_offer}"
        )

        if self.provider == "gemini":
            client = genai.Client(api_key=self.api_key)
            resp = client.models.generate_content(
                model=self.model or "gemini-2.5-flash",
                contents=f"{system_prompt}\n\n{user_prompt}",
            )
            return (resp.text or "").strip()

        endpoint = (
            "https://api.groq.com/openai/v1/chat/completions"
            if self.provider == "groq"
            else "https://api.openai.com/v1/chat/completions"
        )
        default_model = "llama-3.3-70b-versatile" if self.provider == "groq" else "gpt-4o-mini"
        chosen_model = self.model or default_model
        payload: dict[str, Any] = {
            "model": chosen_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.3,
            "max_tokens": 180,
        }
        if "gpt-oss" in chosen_model:
            payload["reasoning_effort"] = "low"
            payload["max_tokens"] = 320

        async with httpx.AsyncClient(timeout=12.0) as client:
            res = await client.post(
                endpoint,
                headers={"Authorization": f"Bearer {self.api_key}"},
                json=payload,
            )
            res.raise_for_status()
            data = res.json()
            return data["choices"][0]["message"]["content"].strip()

    def _local_rag_reply(
        self,
        case: dict[str, Any],
        rep_utterance: str,
        history: list[str],
        steers: list[str],
        cited: list[PolicyClause],
        detected_offer: float | None,
    ) -> str:
        joined_history = " ".join(history)
        fresh = [c for c in cited if c.section not in joined_history]
        top = fresh[0] if fresh else (cited[0] if cited else None)
        citation = f"Under {top.section}, {top.text}" if top else f"Our goal is {case['goal']}"

        if steers:
            latest_steer = steers[-1]
            return (
                f"Thank you for checking. Per the account holder's instruction, {latest_steer}. "
                f"Also note {citation}"
            )

        if detected_offer is not None:
            if detected_offer >= case["target_amount"]:
                return (
                    f"Thank you for confirming the ${detected_offer:.0f} adjustment. "
                    "I have sent that settlement to the account holder for final PIN authorization now."
                )
            return (
                f"I appreciate the ${detected_offer:.0f} offer, and I have flagged it for account-holder review, "
                f"though {citation} Please check if the full ${case['target_amount']:.0f} can be applied."
            )

        lower = rep_utterance.lower()
        if any(w in lower for w in ("non-refundable", "policy", "sorry", "cannot", "can't", "not allow")):
            return f"I understand, however {citation} Could you apply that adjustment under our agreement?"

        if history:
            return f"Got it. Following up on that point, {citation} Can we move forward with that adjustment?"

        return f"Thanks for taking my call regarding {case['title']}. {citation} How can we get this resolved today?"

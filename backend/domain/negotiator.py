"""Negotiation engine with PII redaction, RAG policy citation, steer injection, and settlement detection."""

from dataclasses import dataclass
import logging
import os
import re
from typing import Any
from google import genai
import httpx
from domain.rag_policy import PolicyClause, PolicyRAG

logger = logging.getLogger(__name__)

CARD_OR_ACCT_RE = re.compile(r"\b(?:\d[ -]*?){10,16}\b")
OTP_PIN_RE = re.compile(r"\b(otp|pin|cvv|code)\s*(?:is|:)?\s*(\d{3,6})\b", re.IGNORECASE)
OFFER_AMOUNT_RE = re.compile(
    r"(?:\$\s*(\d+(?:\.\d{1,2})?)|\b(\d+(?:\.\d{1,2})?)\s*(?:dollars?|usd|bucks)\b)",
    re.IGNORECASE,
)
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
    offer_keywords = ("offer", "approve", "credit", "refund", "waive", "reimburse", "instead", "adjust")
    if any(kw in lower for kw in offer_keywords):
        match = OFFER_AMOUNT_RE.search(rep_text)
        if match:
            raw_num = match.group(1) or match.group(2)
            if raw_num:
                return float(raw_num)
    return None


@dataclass
class TurnResult:
    reply_text: str
    cited_clauses: list[PolicyClause]
    detected_offer: float | None
    pii_redacted: bool
    llm_used: str = "local_rag"
    fallback_reason: str = ""


class AdvocateNegotiator:
    """Generates voice-ready advocate replies grounded in RAG policy clauses and human steer."""

    def _select_clauses(
        self,
        all_clauses: list[dict[str, str]],
        case_goal: str,
        sanitized_rep: str,
        history: list[str],
    ) -> list[PolicyClause]:
        rag = PolicyRAG(all_clauses)
        lower_rep = sanitized_rep.lower()
        joined_history = " ".join(history)

        asks_other = any(
            phrase in lower_rep
            for phrase in ("other policy", "other policies", "another policy", "any other", "what else", "all policies")
        )
        if asks_other and all_clauses:
            uncited = [
                PolicyClause(
                    clause_id=c["clause_id"],
                    section=c["section"],
                    title=c["title"],
                    text=c["text"],
                    score=1.0,
                )
                for c in all_clauses
                if c["section"] not in joined_history
            ]
            if uncited:
                return uncited[:2]

        cited = rag.retrieve(sanitized_rep, top_k=2)
        if not cited or cited[0].score < 0.5:
            cited = rag.retrieve(f"{case_goal} {sanitized_rep}", top_k=2)
        return cited

    async def generate_turn(
        self,
        case: dict[str, Any],
        rep_utterance: str,
        history: list[str],
        steers: list[str],
    ) -> TurnResult:
        provider = os.getenv("LLM_PROVIDER", "mock").strip().lower()
        model = os.getenv("LLM_MODEL", "gemini-2.5-flash").strip()
        api_key = os.getenv("LLM_API_KEY", "").strip()

        sanitized_rep, pii_redacted = redact_pii(rep_utterance)
        all_clauses = case.get("clauses", [])
        cited = self._select_clauses(all_clauses, case["goal"], sanitized_rep, history)
        detected_offer = detect_settlement_offer(sanitized_rep)
        fallback_reason = ""

        if provider != "mock" and api_key:
            try:
                reply = await self._call_llm(
                    provider, model, api_key, case, sanitized_rep, history, steers, cited, all_clauses, detected_offer
                )
                if reply and verify_rag_grounding(reply, all_clauses):
                    return TurnResult(
                        reply_text=reply,
                        cited_clauses=cited,
                        detected_offer=detected_offer,
                        pii_redacted=pii_redacted,
                        llm_used=f"{provider}:{model}",
                    )
                fallback_reason = "empty_or_ungrounded_llm_reply"
            except Exception as exc:
                fallback_reason = f"{type(exc).__name__}: {str(exc)[:120]}"
                logger.warning("LLM call failed (%s), using RAG fallback: %s", provider, fallback_reason)
        elif provider != "mock" and not api_key:
            fallback_reason = "missing_LLM_API_KEY"

        reply = self._local_rag_reply(case, sanitized_rep, history, steers, cited, all_clauses, detected_offer)
        return TurnResult(
            reply_text=reply,
            cited_clauses=cited,
            detected_offer=detected_offer,
            pii_redacted=pii_redacted,
            llm_used="local_rag",
            fallback_reason=fallback_reason,
        )

    async def _call_llm(
        self,
        provider: str,
        model: str,
        api_key: str,
        case: dict[str, Any],
        rep_utterance: str,
        history: list[str],
        steers: list[str],
        cited: list[PolicyClause],
        all_clauses: list[dict[str, str]],
        detected_offer: float | None,
    ) -> str:
        cited_block = "\n".join(f"- {c.section} ({c.title}): {c.text}" for c in cited) or "No specific clause retrieved."
        cited_ids = {c.section for c in cited}
        other_block = "\n".join(
            f"- {c['section']} ({c['title']}): {c['text']}"
            for c in all_clauses
            if c["section"] not in cited_ids
        ) or "None"
        steer_block = "\n".join(f"- HUMAN OPERATOR STEER: {s}" for s in steers) if steers else "None"
        hist_block = "\n".join(history[-6:])

        system_prompt = (
            "You are AdvocateCall, a calm, firm, polite consumer billing advocate speaking on a live phone call.\n"
            "Rules:\n"
            "1. Reply in 1 to 2 natural, concise spoken sentences suitable for Twilio TTS (no markdown, no bullets, no asterisks).\n"
            "2. Directly address what the Support Rep just said using the Top Retrieved Clauses (or Other Clauses if asked about additional policies), citing the exact section number (e.g., Section 2.1).\n"
            "3. Follow any HUMAN OPERATOR STEER instruction immediately.\n"
            "4. NEVER finalize or accept a dollar settlement yourself—if an offer is detected, say you are forwarding that exact amount for account-holder PIN approval."
        )
        user_prompt = (
            f"Provider: {case['provider']}\n"
            f"Dispute Goal: {case['goal']}\n"
            f"Target Amount: ${case['target_amount']:.2f}\n"
            f"Top Retrieved Policy Clauses:\n{cited_block}\n"
            f"Other Indexed Clauses in Agreement:\n{other_block}\n"
            f"Steer Instructions:\n{steer_block}\n"
            f"Recent Spoken Context (truncated on interrupts):\n{hist_block}\n"
            f"Support Rep Just Said: {rep_utterance}\n"
            f"Detected Offer Amount: {detected_offer}"
        )

        if provider == "gemini":
            client = genai.Client(api_key=api_key)
            resp = client.models.generate_content(
                model=model or "gemini-2.5-flash",
                contents=f"{system_prompt}\n\n{user_prompt}",
            )
            return (resp.text or "").strip()

        endpoint = (
            "https://api.groq.com/openai/v1/chat/completions"
            if provider == "groq"
            else "https://api.openai.com/v1/chat/completions"
        )
        default_model = "llama-3.3-70b-versatile" if provider == "groq" else "gpt-4o-mini"
        chosen_model = model or default_model
        payload: dict[str, Any] = {
            "model": chosen_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.35,
            "max_tokens": 180,
        }
        if "gpt-oss" in chosen_model:
            payload["reasoning_effort"] = "low"
            payload["max_tokens"] = 320

        async with httpx.AsyncClient(timeout=12.0) as client:
            res = await client.post(
                endpoint,
                headers={"Authorization": f"Bearer {api_key}"},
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
        all_clauses: list[dict[str, str]],
        detected_offer: float | None,
    ) -> str:
        joined_history = " ".join(history)
        fresh = [c for c in cited if c.section not in joined_history]
        if not fresh and all_clauses:
            uncited = [
                PolicyClause(c["clause_id"], c["section"], c["title"], c["text"], 0.0)
                for c in all_clauses
                if c["section"] not in joined_history
            ]
            top = uncited[0] if uncited else (cited[0] if cited else None)
        else:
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
        if any(w in lower for w in ("non-refundable", "policy", "sorry", "cannot", "can't", "not allow", "won't")):
            return f"I understand, however {citation} Could you apply that adjustment under our agreement?"

        if history:
            return f"Got it. Following up on that point, {citation} Can we move forward with that adjustment?"

        return f"Thanks for taking my call regarding {case['title']}. {citation} How can we get this resolved today?"

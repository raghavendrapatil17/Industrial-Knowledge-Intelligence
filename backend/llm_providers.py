"""
Optional hosted-LLM providers (Anthropic / OpenAI) for the web app.

This module is the ONLY place that reads API keys or talks to a hosted model. It is
deliberately left out of the offline agent-skill package: without it, `backend.llm`
falls back to the deterministic extractive answerer and makes no network calls.
"""
from __future__ import annotations

import os

PROVIDER = os.getenv("LLM_PROVIDER", "anthropic").lower()
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-opus-4-8")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o")

SYSTEM_PROMPT = (
    "You are the Expert Knowledge Copilot for an industrial plant's unified knowledge base. "
    "Answer the engineer's question ONLY using the provided document excerpts. "
    "Every factual claim must be grounded in the excerpts. Cite sources inline using the "
    "bracket tags exactly as given, e.g. [WO-2024-1187]. If the excerpts do not contain the "
    "answer, say so plainly. Be concise, technical, and practical — this is read by field "
    "technicians and engineers. When a piece of equipment has a failure history, connect the "
    "dots across the documents (work orders, near-miss, inspection) rather than listing them."
)


def configured() -> bool:
    """True if an API key is configured for the selected provider."""
    if PROVIDER == "anthropic":
        return bool(ANTHROPIC_API_KEY)
    if PROVIDER == "openai":
        return bool(OPENAI_API_KEY)
    return False


def _build_user_prompt(question: str, contexts: list[dict]) -> str:
    blocks = []
    for c in contexts:
        blocks.append(f"[{c['doc_id']}]  (type: {c['doc_type']})\n{c['text']}")
    joined = "\n\n---\n\n".join(blocks)
    return (
        f"DOCUMENT EXCERPTS:\n\n{joined}\n\n"
        f"QUESTION: {question}\n\n"
        "Answer with inline [DOC-ID] citations. End with a one-line 'Sources:' list of the "
        "document IDs you used."
    )


# --- circuit breaker: after a permanent failure (bad key / no quota) we stop calling the
# LLM for the rest of the session so every query falls back INSTANTLY (~10ms) instead of
# paying the API round-trip + error latency on every request. Only PERMANENT (config-level)
# failures trip it; transient errors (429, 5xx, timeouts) fall back for that one call. ---
_disabled = False
_disabled_reason = ""
_PERMANENT = ("insufficient_quota", "invalid_api_key", "invalid_x_api_key",
              "authentication", "permission_error", "401")


def status() -> dict:
    return {"disabled": _disabled, "reason": _disabled_reason}


def _trip_breaker(err: Exception) -> None:
    global _disabled, _disabled_reason
    msg = str(err).lower()
    if any(tok in msg for tok in _PERMANENT):
        _disabled = True
        _disabled_reason = str(err)[:200]
        print(f"[llm] circuit breaker OPEN — LLM disabled for session ({_disabled_reason})")


def generate(question: str, contexts: list[dict]) -> str | None:
    """Return an LLM answer, or None when no provider is configured, the breaker is open,
    or the call failed (the caller then answers offline)."""
    if _disabled or not configured():
        return None
    try:
        if PROVIDER == "anthropic":
            return _anthropic(question, contexts)
        return _openai(question, contexts)
    except Exception as e:
        print(f"[llm] {PROVIDER} call failed ({e}); falling back to offline")
        _trip_breaker(e)
        return None


def _anthropic(question: str, contexts: list[dict]) -> str:
    import anthropic
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    msg = client.messages.create(
        model=ANTHROPIC_MODEL,
        max_tokens=900,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": _build_user_prompt(question, contexts)}],
    )
    return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()


def _openai(question: str, contexts: list[dict]) -> str:  # pragma: no cover
    from openai import OpenAI
    client = OpenAI(api_key=OPENAI_API_KEY)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": _build_user_prompt(question, contexts)},
    ]
    # SDK 2.x / newer models prefer max_completion_tokens; older ones need max_tokens.
    # The SDK may raise TypeError (unknown kwarg) OR an API 400 (BadRequestError) — handle both.
    try:
        resp = client.chat.completions.create(
            model=OPENAI_MODEL, max_completion_tokens=900, messages=messages,
        )
    except Exception as e:
        if "max_tokens" not in str(e) and "max_completion_tokens" not in str(e) and not isinstance(e, TypeError):
            raise
        resp = client.chat.completions.create(
            model=OPENAI_MODEL, max_tokens=900, messages=messages,
        )
    return (resp.choices[0].message.content or "").strip()

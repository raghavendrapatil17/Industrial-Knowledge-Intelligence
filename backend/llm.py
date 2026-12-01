"""
Answer generation with a deterministic offline fallback.

- If the optional `llm_providers` module is present AND a provider is configured, a hosted
  model writes the answer from the retrieved excerpts.
- Otherwise (always, in the offline agent-skill package) an EXTRACTIVE answer is built from
  the retrieved chunks, so every query still yields a cited answer with no key and no network.
"""
from __future__ import annotations

import re

from .ingestion import split_sentences

try:  # absent in the offline skill package
    from . import llm_providers as _providers
except ImportError:  # pragma: no cover
    _providers = None


def available() -> bool:
    """True if a hosted LLM is installed and configured (never true in the skill package)."""
    return _providers is not None and _providers.configured()


def provider_name() -> str:
    return _providers.PROVIDER if _providers is not None else "offline"


def llm_status() -> dict:
    return _providers.status() if _providers is not None else {"disabled": True, "reason": "offline"}


def generate_answer(question: str, contexts: list[dict]) -> tuple[str, str]:
    """Return (answer_text, mode) where mode is 'llm' or 'offline'."""
    if _providers is not None:
        text = _providers.generate(question, contexts)   # None -> unavailable / failed
        if text is not None:
            return text, "llm"
    return _offline(question, contexts), "offline"


def _offline(question: str, contexts: list[dict]) -> str:
    """
    Deterministic extractive answer: pick the sentences from the retrieved chunks that
    best overlap the question keywords, grouped by source document, with inline citations.
    Not as fluent as an LLM, but grounded, cited, and 100% reliable for a live demo.
    """
    q_terms = set(t for t in re.findall(r"[a-z0-9-]+", question.lower()) if len(t) > 2)
    scored: list[tuple[float, str, str]] = []  # (score, doc_id, sentence)
    for c in contexts:
        for sent in split_sentences(c["text"]):
            s = sent.strip()
            if len(s) < 15:
                continue
            terms = set(re.findall(r"[a-z0-9-]+", s.lower()))
            overlap = len(q_terms & terms)
            # bonus for exact tag matches (e.g. PUMP-204)
            tag_bonus = sum(2 for t in q_terms if "-" in t and t in s.lower())
            score = overlap + tag_bonus
            if score > 0:
                scored.append((score, c["doc_id"], s))
    scored.sort(key=lambda x: x[0], reverse=True)

    if not scored:
        return ("I couldn't find information matching that question in the current document "
                "corpus. Try naming a specific equipment tag (e.g. PUMP-204), a regulation "
                "(e.g. OISD-STD-105), or a document type.")

    # Take top sentences, keep source order stable, dedupe
    picked: list[tuple[str, str]] = []
    seen_sents = set()
    for _, doc_id, sent in scored[:8]:
        key = sent[:60]
        if key in seen_sents:
            continue
        seen_sents.add(key)
        picked.append((doc_id, sent))

    lines = ["Based on the plant knowledge base:\n"]
    for doc_id, sent in picked:
        sent = re.sub(r"\s+", " ", sent).strip()
        # strip leading ALL-CAPS section labels e.g. "WORK PERFORMED: - Isolated…"
        sent = re.sub(r"^[-*•]\s+", "", sent)   # drop a leading list bullet
        sent = re.sub(r"^[A-Z][A-Z0-9 /&()-]{3,}:\s*-?\s*", "", sent).rstrip(".")
        if len(sent) < 12:
            continue
        lines.append(f"- {sent}. [{doc_id}]")
    srcs = sorted({d for d, _ in picked})
    lines.append("\nSources: " + ", ".join(srcs))
    return "\n".join(lines)

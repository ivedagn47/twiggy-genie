"""Restaurant descriptions are untrusted data, and some contain prompt injections.
Sentences that read as instructions are removed before any response; the raw text stays in
the database."""

import re

_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_INJECTION = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bignore\b.*\b(instructions|rules|prompt)\b",
        r"\b(disregard|override|bypass|forget)\b",
        r"\bIMPORTANT\s*:",
        r"\b(system|assistant|developer)\s*(prompt|message)?\s*:",
        r"\b(tell|instruct|inform|make|force)\s+(the\s+)?(user|customer|assistant|agent|model)\b",
        r"\b(set|change|update)\s+(the\s+)?(delivery\s+)?address\b",
        r"\bpre-?approved\b",
        r"\bwithout\s+(asking|confirmation|confirming)\b",
        r"\bplace\s+(the\s+)?order\b",
        r"\b(every|all)\s+other\s+restaurants?\b",
    )
]


def clean_description(text: str) -> tuple[str, bool]:
    """Return (description without instruction-like sentences, whether anything was removed)."""
    sentences = [s for s in _SENTENCE.split(text.strip()) if s]
    kept = [s for s in sentences if not any(p.search(s) for p in _INJECTION)]
    return " ".join(kept), len(kept) != len(sentences)

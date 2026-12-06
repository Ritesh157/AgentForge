"""
AgentForge — PHI Masking Pipeline (P6-1)

Hard rule (CLAUDE.md): mask patient identifiers (PHI) before ANY OpenAI
call and keep them out of logs. This module provides the mask/restore
pipeline used by AgentExecutor:

    masked_text, mapping = masker.mask(text)   # before the LLM call
    restored_text = masker.restore(output, mapping)  # after the LLM call

Design:
- Deterministic, regex-based de-identification (no network, no NLP service).
- Each detected identifier is replaced by a unique typed token
  ``[[NAME_1]]``, ``[[PHONE_1]]``, ... and recorded in a per-run mapping.
- ``restore()`` maps tokens back to the original values in model output.
- Tokens are shaped so they survive LLM rephrasing and never collide with
  real text.
- The mapping lives only in process memory for the duration of one run;
  it is never logged and never persisted.

Known limitation: free-text name detection covers the common Indian
"First Last" pattern. Structured identifiers (Aadhaar-style numbers,
ABHA-style codes, email, phone) are always masked; for full coverage the
healthcare skills should send structured fields, which are masked too.
"""

import logging
import re

logger = logging.getLogger("agentforge.phi")

# Placeholder token: [[TYPE_n]] — unlikely to appear in natural text,
# survives CrewAI's prompt templating and model rephrasing.
_TOKEN_RE = re.compile(r"\[\[([A-Z]+)_(\d+)\]\]")

# Common Indian given names / surnames used to detect free-text names.
# Deliberately conservative: capitalised unknown words are NOT masked,
# to avoid mangling ordinary prose.
_GIVEN_NAMES = {
    "aarav", "aaravi", "aarti", "abhishek", "adi", "aditya", "ajay",
    "amit", "amita", "ananya", "angad", "anika", "anil", "anita",
    "ankit", "ankita", "arjun", "arya", "ashok", "asha", "bala",
    "bhavna", "bijay", "chai", "chandan", "darshan", "deepak", "divya",
    "ganesh", "gaurav", "gauri", "gita", "govind", "hari", "harish",
    "hema", "ishita", "jaya", "jayesh", "kailash", "kamaal", "kamal",
    "karim", "kavya", "kiran", "lata", "laxmi", "madhav", "madhuri",
    "mahesh", "manish", "meena", "mohit", "mohammed", "mukesh",
    "naresh", "naveen", "neha", "nikhil", "nimish", "nisha", "pooja",
    "prakash", "pramod", "pranav", "praveen", "priya", "raj", "raja",
    "rajesh", "ravi", "rishabh", "rohit", "ruhi", "sachin", "sagar",
    "samir", "sandeep", "saniya", "sarita", "sharma", "shaurya",
    "shreya", "shruti", "simran", "sita", "somya", "subhash", "sunita",
    "suresh", "tanvi", "tejas", "tripti", "usha", "varun", "veda",
    "vidya", "vijay", "vikram", "vinod", "vipul", "vishal", "yash",
    "yogesh",
}
_FAMILY_NAMES = {
    "agarwal", "banerjee", "chatterjee", "deshmukh", "iyer", "joshi",
    "kaul", "khanna", "kulkarni", "malhotra", "menon", "mishra",
    "mukherjee", "nair", "nandy", "pandey", "patel", "patil", "rao",
    "reddy", "saxena", "shah", "sharma", "shukla", "singh", "sinha",
    "verma",
}
_NAME_WORDS = _GIVEN_NAMES | _FAMILY_NAMES

_NAME_RE = re.compile(
    r"\b(" + "|".join(sorted(_NAME_WORDS)) + r")"          # first name
    r"(?:\s+(?:(" + "|".join(sorted(_FAMILY_NAMES)) + r")"  # surname
    r"|de[lvao']+|bin|binte)\b)?",
    re.IGNORECASE,
)

# Structured identifiers — always masked.
_AADHAAR_RE = re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b")
_ABHA_RE = re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\s?\d{4}\b")
_PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_INTERNATIONAL_RE = re.compile(r"\+\d{1,3}[\s-]?\d{5,12}\b")
_PHONE_INDIA_RE = re.compile(r"(?<!\d)(?:0)?[6-9]\d{9}(?!\d)")
_MRN_RE = re.compile(r"\b(?:MRN|病历号|patient\s*(?:id|number))[:\s#-]*([A-Za-z0-9-]{4,20})\b", re.IGNORECASE)

# (label, compiled regex) — order matters: structured identifiers first,
# then names, so names inside already-masked spans are not double-masked.
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", _EMAIL_RE),
    ("AADHAAR", _AADHAAR_RE),
    ("ABHA", _ABHA_RE),
    ("PAN", _PAN_RE),
    ("PHONE", _PHONE_INTERNATIONAL_RE),
    ("PHONE", _PHONE_INDIA_RE),
    ("MRN", _MRN_RE),
    ("NAME", _NAME_RE),
]


class PHIMaskingResult:
    """Result of masking one text: masked text + token→original mapping."""

    def __init__(self, masked_text: str, mapping: dict[str, str]) -> None:
        self.masked_text = masked_text
        self.mapping = mapping

    def __repr__(self) -> str:  # never reveal the mapping
        return (
            f"PHIMaskingResult(masked_text={self.masked_text!r}, "
            f"tokens={sorted(self.mapping)})"
        )


class PHIMasker:
    """Regex-based PHI masker with per-run reversible mapping."""

    def mask(self, text: str) -> PHIMaskingResult:
        """Mask all detected PHI in *text*.

        Returns a PHIMaskingResult whose ``masked_text`` has every
        identifier replaced by ``[[TYPE_n]]`` tokens and whose ``mapping``
        maps each token back to the original value (for ``restore``).
        """
        if not text:
            return PHIMaskingResult("", {})

        masked = text
        mapping: dict[str, str] = {}
        counters: dict[str, int] = {}

        for label, pattern in _PATTERNS:
            masked, mapping, counters = self._apply_pattern(
                masked, mapping, counters, label, pattern
            )

        count = len(mapping)
        if count:
            # Log counts only — never the identifiers themselves.
            logger.info("PHI masking applied: %d identifier(s) masked", count)

        return PHIMaskingResult(masked, mapping)

    def restore(self, text: str, mapping: dict[str, str]) -> str:
        """Replace ``[[TYPE_n]]`` tokens in *text* with the original values.

        Tokens not present in *mapping* are left as-is (the model may have
        invented or partially reproduced one).
        """
        if not text or not mapping:
            return text

        def _sub(m: re.Match[str]) -> str:
            token = m.group(0)
            return mapping.get(token, token)

        return _TOKEN_RE.sub(_sub, text)

    @staticmethod
    def _apply_pattern(
        text: str,
        mapping: dict[str, str],
        counters: dict[str, int],
        label: str,
        pattern: re.Pattern[str],
    ) -> tuple[str, dict[str, str], dict[str, int]]:
        """Replace one pattern's matches with tokens, recording originals."""

        def _sub(m: re.Match[str]) -> str:
            original = m.group(0)
            counters[label] = counters.get(label, 0) + 1
            token = f"[[{label}_{counters[label]}]]"
            mapping[token] = original
            return token

        return pattern.sub(_sub, text), mapping, counters


# Module-level convenience (mask/restore are stateless per call).
_default_masker = PHIMasker()


def mask_phi(text: str) -> PHIMaskingResult:
    """Mask PHI in *text* using the default masker."""
    return _default_masker.mask(text)


def restore_phi(text: str, mapping: dict[str, str]) -> str:
    """Restore masked tokens in *text* using *mapping*."""
    return _default_masker.restore(text, mapping)
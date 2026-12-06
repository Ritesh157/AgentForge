"""
AgentForge — General Skills (P6-4)

Four cross-domain skills usable by any agent, whatever its domain:

- ``document_qa``        — answer a question over a supplied document.
- ``data_extraction``    — extract structured fields from unstructured text.
- ``report_generation``  — build a formatted (Markdown) report from sections.
- ``web_search``         — rank and filter supplied web-search results.

Each skill is deterministic and offline (no network, no LLM call): it
parses the JSON input an agent hands it and returns a structured dict.
The agent's CrewAI crew reasons over that structured output with the LLM.
``web_search`` therefore consumes results already fetched by a search
provider; it never performs a live HTTP call from skill code.

Skills are registered into the global ``tool_registry`` by
:func:`register_general_skills` so :class:`AgentExecutor` can resolve
them by name from ``AgentConfig.tools``.

Hard rules honoured here:
- No API keys, no network calls in skill code.
- PHI hard rule: the base class masks any PHI that slips into string
  input before the skill sees it, and these skills never re-identify it.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from .base_skill import BaseSkill

logger = logging.getLogger("agentforge.skills.general")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_WORD_RE = re.compile(r"[A-Za-z0-9]+")

# Question/stop words ignored when matching a question to document text.
_STOPWORDS = frozenset(
    """a an the what which who whom whose when where why how much many
    is are was were be been do does did done of in on at to for from by
    with about over between into and or but not no yes it its this that
    these those as per given""".split()
)

# Light suffix stripper so "require" matches "requires"/"required" when
# scoring a question against document sentences (deterministic, no deps).
_SUFFIXES = ("ing", "ies", "es", "ed", "s")

# Irregular verb forms mapped to a shared stem ("require"/"requires"/
# "required" all become "requir"); the generic suffix stripper below
# already handles -ing/-ed/-ies forms for most other words.
_IRREGULAR_STEMS = {
    "require": "requir",
    "requires": "requir",
    "required": "requir",
}

# Sentence splitter: split after a full stop followed by whitespace and a
# capital letter, or after ! / ?, so decimals like "2.0" stay intact.
_SENTENCE_RE = re.compile(r"(?:(?<=\.)\s+(?=[A-Z])|(?<=[!?])\s+)")

# Built-in extraction field patterns, applied in order; first match wins.
_DEFAULT_FIELD_PATTERNS: dict[str, str] = {
    "email": r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
    "url": r"https?://[^\s]+",
    "phone": r"(?:\+\d{1,3}[\s-]?)?\b[6-9]\d{9}\b",
    "date": r"\b\d{4}-\d{2}-\d{2}\b",
    "amount": r"\b(?:INR|USD|EUR|₹|\$|€)\s?[\d,]+(?:\.\d{1,2})?\b",
    "invoice_number": r"\b[A-Z]{2,4}[-/]\d{4}[-/]\d+\b",
    "order_id": r"\b[A-Z]{2,4}\d{6,}\b",
    "vendor": r"\bfrom\s+([A-Z][\w&.-]*(?:\s+[A-Z][\w&.-]*)*)",
    "due_date": r"\bdue\s+(?:by\s+)?(\d{4}-\d{2}-\d{2})\b",
    "total_amount": r"(?:INR|USD|EUR|₹|\$|€)?\s?([\d,]+\.\d{2})\b",
    "percentage": r"\b\d+(?:\.\d+)?\s?%",
}


def _as_list(value: Any) -> list[Any]:
    """Return *value* as a list (empty list for None/invalid)."""
    if isinstance(value, list):
        return value
    return []


def _as_dict(value: Any) -> dict[str, Any]:
    """Return *value* as a dict (empty dict for None/invalid)."""
    if isinstance(value, dict):
        return value
    return {}


def _round(value: float, digits: int = 2) -> float:
    """Round to *digits*, normalising -0.0 to 0.0."""
    result = round(value, digits)
    return 0.0 if result == 0 else result


def _tokenize(text: str) -> list[str]:
    """Lowercased word tokens, stop words removed."""
    return [
        w.lower()
        for w in _WORD_RE.findall(text)
        if w.lower() not in _STOPWORDS
    ]


def _stem(word: str) -> str:
    """Very light suffix stripping for question-vs-document matching."""
    if word in _IRREGULAR_STEMS:
        return _IRREGULAR_STEMS[word]
    if len(word) > 4:
        for suffix in _SUFFIXES:
            if word.endswith(suffix):
                return word[: -len(suffix)]
    return word


# ---------------------------------------------------------------------------
# document_qa
# ---------------------------------------------------------------------------


class DocumentQASkill(BaseSkill):
    """Answers a question over a supplied document by locating the best
    matching sentences and returning them as cited evidence."""

    name: str = "document_qa"
    description: str = (
        "Answers a question over a document. Input: JSON with 'document' "
        "(text) and 'question'. Finds the document sentences that address "
        "the question and returns them as evidence with the answer; when "
        "the document does not address the question it says so instead of "
        "inventing an answer."
    )
    domain: str = "general"
    tags: list[str] = ["general", "document", "qa"]

    #: Minimum token overlap (question vs sentence) to count as a hit.
    MIN_MATCH_RATIO: float = 0.34
    #: Sentences returned as evidence (most relevant first).
    MAX_EVIDENCE: int = 3

    def execute(self, input_data: Any) -> dict[str, Any]:
        data = self._to_dict(input_data)
        document = data.get("document")
        question = data.get("question")
        if not isinstance(document, str) or not document.strip():
            return {
                "skill": self.name,
                "error": "No document provided; input must contain a "
                "'document' text.",
            }
        if not isinstance(question, str) or not question.strip():
            return {
                "skill": self.name,
                "error": "No question provided; input must contain a "
                "'question'.",
            }

        question_tokens = {_stem(t) for t in _tokenize(question)}
        if not question_tokens:
            return {
                "skill": self.name,
                "found": False,
                "question": question,
                "answer": (
                    "The question contained no searchable words; cannot "
                    "locate an answer in the document."
                ),
                "evidence": [],
            }

        # Score every sentence by the fraction of question tokens it hits.
        sentences = [
            s.strip()
            for s in _SENTENCE_RE.split(document)
            if s.strip()
        ]
        scored: list[tuple[float, int, int, str]] = []
        for position, sentence in enumerate(sentences):
            sentence_tokens = {_stem(t) for t in _tokenize(sentence)}
            if not sentence_tokens:
                continue
            question_set = set(question_tokens)
            ratio = len(question_set & sentence_tokens) / len(question_set)
            # Rank by (match ratio, distinct hits, earliest position):
            # coverage of the question matters most; a sentence covering
            # more of the question beats one that merely repeats a keyword.
            hits = sum(1 for t in question_set if t in sentence_tokens)
            scored.append((ratio, hits, -position, sentence))

        scored.sort(reverse=True)
        best = scored[0][3] if scored else ""
        evidence = [
            entry[3]
            for entry in scored
            if entry[0] >= self.MIN_MATCH_RATIO and entry[1] > 0
        ][: self.MAX_EVIDENCE]

        if not evidence:
            return {
                "skill": self.name,
                "found": False,
                "question": question,
                "answer": (
                    "The document does not contain information that "
                    "answers this question."
                ),
                "evidence": [],
            }

        return {
            "skill": self.name,
            "found": True,
            "question": question,
            "answer": best,
            "evidence": evidence,
        }


# ---------------------------------------------------------------------------
# data_extraction
# ---------------------------------------------------------------------------


class DataExtractionSkill(BaseSkill):
    """Extracts requested fields from unstructured text using built-in or
    supplied regex patterns. Missing fields are reported, never invented."""

    name: str = "data_extraction"
    description: str = (
        "Extracts structured fields from unstructured text. Input: JSON "
        "with 'text' and 'fields' (list of field names such as email, "
        "date, amount, invoice_number, percentage, phone, url or "
        "total_amount), optional 'patterns' (field -> regex override). "
        "Returns matched values with confidence; fields not found are "
        "listed as missing."
    )
    domain: str = "general"
    tags: list[str] = ["general", "extraction", "nlp"]

    #: High confidence: exact named field or an override pattern.
    CONFIDENCE_HIGH: float = 0.9
    #: Medium confidence: built-in generic pattern match.
    CONFIDENCE_MEDIUM: float = 0.75
    #: Longest match to keep when several are found.
    CONFIDENCE_BONUS: float = 0.05
    CONFIDENCE_MAX: float = 0.95

    def execute(self, input_data: Any) -> dict[str, Any]:
        data = self._to_dict(input_data)
        text = data.get("text")
        fields = data.get("fields")
        if not isinstance(text, str) or not text.strip():
            return {
                "skill": self.name,
                "error": "No text provided; input must contain a 'text' "
                "string.",
            }
        field_list = _as_list(fields)
        if not field_list:
            return {
                "skill": self.name,
                "error": "No fields provided; input must contain a "
                "'fields' list of names to extract.",
            }

        overrides = _as_dict(data.get("patterns"))
        extractions: list[dict[str, Any]] = []
        missing: list[str] = []

        for field in field_list:
            if not isinstance(field, str) or not field.strip():
                continue
            field = field.strip()
            pattern = overrides.get(field) or _DEFAULT_FIELD_PATTERNS.get(
                field.lower()
            )
            if not pattern:
                missing.append(field)
                continue
            try:
                matches = re.findall(pattern, text)
            except re.error:
                logger.warning(
                    "Invalid extraction pattern for field '%s'; skipped",
                    field,
                )
                missing.append(field)
                continue
            if not matches:
                missing.append(field)
                continue
            # findall may return tuples for grouped patterns; take the
            # first group member or the full match.
            values = [
                m[0] if isinstance(m, tuple) else m for m in matches
            ]
            value = max(values, key=len)
            if field in overrides:
                confidence = self.CONFIDENCE_HIGH
            else:
                confidence = self.CONFIDENCE_MEDIUM
            confidence = min(
                confidence + self.CONFIDENCE_BONUS, self.CONFIDENCE_MAX
            )
            extractions.append(
                {
                    "field": field,
                    "value": value,
                    "confidence": _round(confidence),
                }
            )

        return {
            "skill": self.name,
            "extractions": extractions,
            "missing_fields": missing,
            "counts": {
                "requested": len(field_list),
                "found": len(extractions),
                "missing": len(missing),
            },
        }


# ---------------------------------------------------------------------------
# report_generation
# ---------------------------------------------------------------------------


class ReportGenerationSkill(BaseSkill):
    """Assembles a formatted Markdown report from the supplied sections.

    The skill only formats and counts; it never invents content. An agent
    hands it the findings other tools produced and gets a structured,
    ready-to-render report back.
    """

    name: str = "report_generation"
    description: str = (
        "Generates a formatted Markdown report. Input: JSON with 'title' "
        "and 'sections' (list of {heading, content}), optional 'author' "
        "and 'date'. Returns the report as Markdown with per-section "
        "stats; sections without a heading are labelled by position."
    )
    domain: str = "general"
    tags: list[str] = ["general", "report", "formatting"]

    def execute(self, input_data: Any) -> dict[str, Any]:
        data = self._to_dict(input_data)
        sections = data.get("sections")
        if not isinstance(sections, list) or not sections:
            return {
                "skill": self.name,
                "error": "No sections provided; input must contain a "
                "'sections' list of {heading, content}.",
            }

        title = str(data.get("title") or "").strip() or "Report"
        author = str(data.get("author") or "").strip()
        date = str(data.get("date") or "").strip()

        lines: list[str] = [f"# {title}", ""]
        meta = []
        if author:
            meta.append(f"Author: {author}")
        if date:
            meta.append(f"Date: {date}")
        if meta:
            lines.append(" · ".join(meta))
            lines.append("")

        section_stats: list[dict[str, Any]] = []
        index = 0
        for sec in sections:
            if not isinstance(sec, dict):
                continue
            index += 1
            heading = str(sec.get("heading") or "").strip()
            content = str(sec.get("content") or "").strip()
            label = heading or f"Section {index}"
            lines.append(f"## {label}")
            lines.append("")
            lines.append(content or "_(no content supplied)_")
            lines.append("")
            section_stats.append(
                {
                    "heading": label,
                    "word_count": len(content.split()),
                }
            )

        total_words = sum(len(str(s.get("content", "")).split()) for s in sections if isinstance(s, dict))
        report_markdown = "\n".join(lines).rstrip() + "\n"

        return {
            "skill": self.name,
            "title": title,
            "author": author or None,
            "date": date or None,
            "report_markdown": report_markdown,
            "stats": {
                "section_count": len(section_stats),
                "word_count": total_words,
                "sections": section_stats,
            },
        }


# ---------------------------------------------------------------------------
# web_search
# ---------------------------------------------------------------------------


class WebSearchSkill(BaseSkill):
    """Ranks and filters web-search results supplied by the agent.

    Hard rule: skill code never performs a live HTTP call. The agent
    supplies results already fetched from a search provider (or a cache);
    this skill validates, ranks and summarises them deterministically.
    """

    name: str = "web_search"
    description: str = (
        "Searches and summarises web content from supplied results. "
        "Input: JSON with 'query' and 'results' (list of {title, url, "
        "snippet}), optional 'max_results'. Validates URLs, drops "
        "unusable entries, ranks by relevance and summarises. Offline: "
        "makes no network calls itself."
    )
    domain: str = "general"
    tags: list[str] = ["general", "search", "web"]

    #: Results returned when 'max_results' is absent.
    DEFAULT_MAX_RESULTS: int = 5
    #: Snippet length cap in characters.
    SNIPPET_LIMIT: int = 300

    _URL_RE = re.compile(r"^https?://", re.IGNORECASE)

    def execute(self, input_data: Any) -> dict[str, Any]:
        # A bare string is treated as the query (no result list supplied).
        if isinstance(input_data, str) and input_data.strip() and not input_data.lstrip().startswith("{"):
            data = {"query": input_data.strip(), "results": []}
        else:
            data = self._to_dict(input_data)

        query = data.get("query")
        if not isinstance(query, str) or not query.strip():
            return {
                "skill": self.name,
                "error": "No query provided; input must contain a 'query'.",
            }
        if "results" not in data or not isinstance(data["results"], list):
            return {
                "skill": self.name,
                "error": "No results provided; input must contain a "
                "'results' list of {title, url, snippet}.",
            }

        query_tokens = set(_tokenize(query))
        max_results = _as_int(data.get("max_results"), self.DEFAULT_MAX_RESULTS)
        max_results = max(1, min(max_results, 20))

        usable: list[dict[str, Any]] = []
        dropped = 0
        for item in data["results"]:
            if not isinstance(item, dict):
                dropped += 1
                continue
            url = str(item.get("url", "")).strip()
            if not self._URL_RE.match(url):
                dropped += 1
                continue
            title = str(item.get("title", "")).strip()
            snippet = " ".join(str(item.get("snippet", "")).split())
            tokens = set(_tokenize(title + " " + snippet))
            overlap = len(query_tokens & tokens)
            score = overlap / len(query_tokens) if query_tokens else 0.0
            usable.append(
                {
                    "title": title or "untitled",
                    "url": url,
                    "snippet": snippet[: self.SNIPPET_LIMIT],
                    "score": _round(score),
                }
            )

        usable.sort(key=lambda r: (r["score"], len(r["title"])), reverse=True)
        ranked = usable[:max_results]
        for position, result in enumerate(ranked, start=1):
            result["rank"] = position
            del result["score"]

        return {
            "skill": self.name,
            "query": query.strip(),
            "results": ranked,
            "counts": {
                "supplied": len(data["results"]),
                "usable": len(usable),
                "dropped": dropped,
                "returned": len(ranked),
            },
            "offline": True,
            "note": (
                "Offline skill: results were supplied by the agent; no "
                "network call was made by this skill."
            ),
        }


def _as_int(value: Any, default: int) -> int:
    """Best-effort int conversion."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

GENERAL_SKILLS: list[type[BaseSkill]] = [
    DocumentQASkill,
    DataExtractionSkill,
    ReportGenerationSkill,
    WebSearchSkill,
]
"""All built-in general skills (P6-4)."""

GENERAL_SKILL_NAMES: list[str] = [
    cls.model_fields["name"].default for cls in GENERAL_SKILLS
]
"""Registered names of the built-in general skills."""


def register_general_skills() -> list[str]:
    """Register the general skills into the global registries.

    Registers into the versioned skill registry (P6-5, ``skill_registry``)
    and mirrors into the plain ``tool_registry``. Idempotent: both registries
    treat re-registering the same class as a no-op, so this is safe to call
    on every application start.

    Returns:
        The registered skill names.
    """
    from app.skills.registry import skill_registry

    for skill_cls in GENERAL_SKILLS:
        skill_registry.register(skill_cls)
    skill_registry.sync_to_tool_registry()
    logger.info(
        "Registered %d general skills: %s",
        len(GENERAL_SKILLS),
        GENERAL_SKILL_NAMES,
    )
    return list(GENERAL_SKILL_NAMES)
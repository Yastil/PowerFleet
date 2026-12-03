"""Markdown corpus -> heading-level sections -> BM25 search."""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

# Keeps identifiers such as e104, px-200, 4.2.0 and 11.8v as single tokens.
_TOKEN = re.compile(r"[a-z0-9]+(?:[-.][a-z0-9]+)*")
_STOPWORDS = frozenset(
    "a an and are as at be by did do does for from had has have how i if in is it its me my "
    "not of on or our should so than that the their there these this to was we were what "
    "when which while who why will with you your see".split()
)
EXCERPT_CHARS = 700


def tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for raw in _TOKEN.findall(text.lower()):
        if raw in _STOPWORDS:
            continue
        tokens.append(_stem(raw))
        if "-" in raw:  # "px-200" should also match "px200" and "200"
            tokens.append(raw.replace("-", ""))
            tokens.extend(_stem(part) for part in raw.split("-") if part not in _STOPWORDS)
    return tokens


def _stem(token: str) -> str:
    """Tiny suffix folding so trips/trip, anomalies/anomaly and troubleshooting/troubleshoot
    match. Identifiers that contain digits are left untouched."""
    if not token.isalpha() or len(token) <= 3:
        return token
    if token.endswith("ies"):
        return token[:-3] + "y"
    for suffix in ("ing", "ed"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 4:
            return token[: -len(suffix)]
    if token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


@dataclass(frozen=True)
class Section:
    source: str  # filename
    title: str  # the document's H1
    heading: str  # the section heading
    text: str
    status: str  # "current" or "superseded"
    doc_note: str  # authority / effective date / status lines under the H1


def load_sections(docs_dir: Path) -> list[Section]:
    sections: list[Section] = []
    for path in sorted(docs_dir.glob("*.md")):
        title, preamble, parts = _split_by_heading(path.read_text(encoding="utf-8"))
        doc_note = " ".join(line.strip() for line in preamble if line.strip())
        status = "superseded" if re.search(r"supersed|legacy|deprecated", doc_note, re.I) else "current"
        if not parts and doc_note:
            parts = [(title, preamble)]
        for heading, lines in parts:
            body = "\n".join(lines).strip()
            if body:
                sections.append(Section(path.name, title, heading, body, status, doc_note))
    return sections


def _split_by_heading(markdown: str) -> tuple[str, list[str], list[tuple[str, list[str]]]]:
    title, preamble, parts = "", [], []
    current: list[str] = preamble
    for line in markdown.splitlines():
        match = re.match(r"^(#{1,6})\s+(.*\S)\s*$", line)
        if match and len(match.group(1)) == 1 and not title:
            title = match.group(2)
        elif match:
            current = []
            parts.append((match.group(2), current))
        else:
            current.append(line)
    return title, preamble, parts


class DocsIndex:
    """Okapi BM25 over sections. The IDF is the Lucene variant, which stays positive when
    a term occurs in more than half of a very small corpus."""

    K1 = 1.5
    B = 0.75

    def __init__(self, sections: list[Section]):
        self.sections = sections
        # The document title (counted twice) and the section heading are indexed with the
        # body, so a section is findable by its document's topic even when its own text
        # never repeats the topic words.
        self._term_counts = [
            Counter(tokenize(f"{s.title} {s.title} {s.heading} {s.text}")) for s in sections
        ]
        self._lengths = [sum(counts.values()) for counts in self._term_counts]
        self._average_length = sum(self._lengths) / max(len(sections), 1)
        document_frequency = Counter(term for counts in self._term_counts for term in counts)
        total = len(sections)
        self._idf = {
            term: math.log(1 + (total - n + 0.5) / (n + 0.5))
            for term, n in document_frequency.items()
        }

    def _score(self, query_terms: list[str], index: int) -> float:
        counts, score = self._term_counts[index], 0.0
        norm = self.K1 * (1 - self.B + self.B * self._lengths[index] / self._average_length)
        for term in set(query_terms):
            frequency = counts.get(term, 0)
            if frequency:
                score += self._idf[term] * frequency * (self.K1 + 1) / (frequency + norm)
        return score

    @classmethod
    def from_dir(cls, docs_dir: Path) -> "DocsIndex":
        return cls(load_sections(docs_dir))

    @property
    def sources(self) -> list[str]:
        return sorted({s.source for s in self.sections})

    def outline(self) -> str:
        """One line per document listing its section headings (no section text)."""
        lines = []
        for source in self.sources:
            parts = [s for s in self.sections if s.source == source]
            flag = " [superseded]" if parts[0].status == "superseded" else ""
            lines.append(f"{source}{flag}: " + "; ".join(s.heading for s in parts))
        return "\n".join(lines)

    def search(self, query: str, limit: int = 4, exclude: set[tuple[str, str]] | None = None) -> list[dict]:
        """Return up to `limit` matching sections, best first. Empty when nothing matches.

        `exclude` holds (source, heading) pairs that the caller already has.
        """
        tokens = tokenize(query)
        if not tokens:
            return []
        scores = [self._score(tokens, index) for index in range(len(self.sections))]
        ranked = sorted(range(len(scores)), key=lambda i: (-scores[i], i))
        top = scores[ranked[0]] if ranked else 0.0
        results = []
        for index in ranked:
            # Drop non-matches and the long tail that only shares a common word.
            if len(results) == limit or scores[index] <= 0 or scores[index] < 0.25 * top:
                break
            if exclude and (self.sections[index].source, self.sections[index].heading) in exclude:
                continue
            section = self.sections[index]
            text = section.text
            if len(text) > EXCERPT_CHARS:
                text = text[:EXCERPT_CHARS].rsplit(" ", 1)[0] + " …"
            results.append(
                {
                    "rank": len(results) + 1,
                    "source": section.source,
                    "document": section.title,
                    "heading": section.heading,
                    "status": section.status,
                    "doc_note": section.doc_note,
                    "score": round(float(scores[index]), 3),
                    "excerpt": text,
                }
            )
        return results

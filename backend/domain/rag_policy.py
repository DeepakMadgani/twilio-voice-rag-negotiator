"""Hybrid BM25 + clause-aware RAG retrieval engine for policy & contract documents."""

from dataclasses import dataclass
import io
import re
from pypdf import PdfReader
from rank_bm25 import BM25Okapi


@dataclass
class PolicyClause:
    clause_id: str
    section: str
    title: str
    text: str
    score: float = 0.0


def extract_text_from_pdf(file_bytes: bytes) -> str:
    """Extract readable text from an uploaded PDF contract."""
    reader = PdfReader(io.BytesIO(file_bytes))
    pages = [page.extract_text() or "" for page in reader.pages]
    return "\n".join(pages).strip()


def parse_clauses(raw_text: str) -> list[dict[str, str]]:
    """Split raw contract text into structured, citable clauses."""
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    clauses: list[dict[str, str]] = []
    section_pattern = re.compile(r"^(§\s*\d+(?:\.\d+)*|Section\s+\d+(?:\.\d+)*|\d+\.\d+)\s*[:\-]?\s*(.+)$", re.IGNORECASE)

    for idx, line in enumerate(lines, start=1):
        match = section_pattern.match(line)
        if match:
            section = match.group(1).replace(" ", "")
            rest = match.group(2).strip()
        else:
            section = f"§{idx}.0"
            rest = line

        if ":" in rest:
            title_part, body_part = rest.split(":", 1)
            title = title_part.strip()[:80]
            body = body_part.strip() or rest
        else:
            words = rest.split()
            title = " ".join(words[:5])
            body = rest

        clauses.append(
            {
                "clause_id": f"CL-{idx:02d}",
                "section": section,
                "title": title,
                "text": body,
            }
        )
    return clauses


STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "can", "could", "do",
    "does", "for", "from", "get", "had", "has", "have", "how", "i", "if", "in",
    "into", "is", "it", "its", "me", "my", "no", "not", "of", "on", "or", "our",
    "per", "please", "sorry", "that", "the", "their", "them", "then", "there",
    "these", "they", "this", "to", "under", "upon", "us", "was", "we", "what",
    "when", "where", "which", "who", "why", "will", "with", "would", "you", "your",
}


def _normalize_token(tok: str) -> str:
    for suffix, repl in (("ations", ""), ("ation", ""), ("ments", "ment"), ("ing", ""), ("ies", "y"), ("ers", "er"), ("ed", ""), ("s", "")):
        if len(tok) > len(suffix) + 3 and tok.endswith(suffix):
            return tok[: -len(suffix)] + repl
    return tok


def _tokenize(text: str) -> list[str]:
    raw = re.findall(r"[a-z0-9]+", text.lower())
    return [_normalize_token(t) for t in raw if t not in STOPWORDS]


class PolicyRAG:
    """Retrieves exact policy sections using BM25 + title & meaningful-token boosting."""

    def __init__(self, clauses: list[dict[str, str]]) -> None:
        self.clauses = clauses
        self._title_tokens = [set(_tokenize(f"{c['section']} {c['title']}")) for c in clauses]
        self._corpus = [_tokenize(f"{c['section']} {c['title']} {c['text']}") for c in clauses]
        self._bm25 = BM25Okapi(self._corpus) if self._corpus else None

    def retrieve(self, query: str, top_k: int = 2) -> list[PolicyClause]:
        if not self.clauses or not self._bm25:
            return []

        q_tokens = _tokenize(query)
        if not q_tokens:
            return []

        scores = self._bm25.get_scores(q_tokens)
        ranked: list[PolicyClause] = []
        q_set = set(q_tokens)

        for idx, clause in enumerate(self.clauses):
            doc_tokens = set(self._corpus[idx])
            overlap = len(q_set & doc_tokens)
            title_overlap = len(q_set & self._title_tokens[idx])
            base = max(0.0, float(scores[idx]))
            combined = base + (0.8 * overlap) + (1.6 * title_overlap)
            ranked.append(
                PolicyClause(
                    clause_id=clause["clause_id"],
                    section=clause["section"],
                    title=clause["title"],
                    text=clause["text"],
                    score=round(combined, 3),
                )
            )

        ranked.sort(key=lambda item: item.score, reverse=True)
        hits = [c for c in ranked[:top_k] if c.score > 0]
        return hits or ranked[:1]

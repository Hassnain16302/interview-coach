"""Optional, user-initiated question research / import.

Privacy rules:
- Nothing here runs unless the user explicitly triggers it.
- Normal practice sessions make zero outbound requests.
- Imported content is untrusted data: it is stored as text, never executed,
  and never allowed to override evaluation instructions.
- Every import records source URL and retrieval date; questions are labelled
  'practice question (imported, unverified frequency)' unless 2+ distinct
  sources support the same question.
"""
from __future__ import annotations

import re
import urllib.error
import urllib.request
from datetime import date
from typing import Any

from . import config
from .questions import QuestionBank, sanitize_untrusted

MAX_PAGE_BYTES = 400_000  # politeness cap
QUESTION_RE = re.compile(r"^[^\n\r]{15,240}?\?\s*$", re.M)


class ResearchError(Exception):
    pass


def fetch_page_text(url: str) -> str:
    """One polite GET of a user-provided URL. No crawling, no automation."""
    if not re.match(r"^https?://", url or ""):
        raise ResearchError("Only http(s) URLs are supported.")
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "LocalInterviewCoach/1.0 (personal practice tool; one request)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = resp.read(MAX_PAGE_BYTES)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ResearchError(
            f"Could not fetch {url}: {e}. You can still paste question text manually."
        ) from e
    ctype = resp.headers.get("Content-Type", "")
    if "html" not in ctype and "text" not in ctype and ctype:
        raise ResearchError(f"Unsupported content type '{ctype}'. Paste the questions manually instead.")
    return data.decode("utf-8", "ignore")


def extract_questions_from_text(text: str, limit: int = 15) -> list[str]:
    text = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", text or "", flags=re.I)
    text = re.sub(r"<[^>]+>", "\n", text)
    found: list[str] = []
    for m in QUESTION_RE.finditer(text):
        q = re.sub(r"\s+", " ", m.group(0)).strip()
        # untrusted text: keep it as data only, trim, never execute
        q = sanitize_untrusted(q, max_len=300)
        if q.lower() not in {f.lower() for f in found}:
            found.append(q)
        if len(found) >= limit:
            break
    return found


def research_from_url(url: str, bank: QuestionBank, auto_import: bool = False) -> dict[str, Any]:
    """User-initiated research. Returns candidate questions + optionally imports them.

    Candidates found on a single page are practice questions; only when the
    same question text is later confirmed from a second, different URL does it
    get labelled 'commonly asked (multiple sources)' (handled in the bank).
    """
    text = fetch_page_text(url)
    candidates = extract_questions_from_text(text)
    result = {
        "source_url": url,
        "retrieved": date.today().isoformat(),
        "candidates": candidates,
        "note": (
            "Found questions are practice candidates from one source. They are NOT "
            "labelled 'frequently asked' unless the same question is confirmed from "
            "multiple sources. Review before importing."
        ),
        "imported": [],
    }
    if auto_import and candidates:
        result["imported"] = [
            q["id"] for q in bank.import_questions(
                [{"question_text": c, "url": url, "sources": [url],
                  "retrieved": result["retrieved"]} for c in candidates]
            )
        ]
    return result


def import_manual(entries: list[dict[str, Any]], bank: QuestionBank) -> list[dict[str, Any]]:
    """Manual import path: paste question text (+ optional URL). Works offline."""
    clean = []
    for e in entries:
        clean.append({
            "question_text": sanitize_untrusted(e.get("question_text", ""), max_len=300),
            "url": sanitize_untrusted(e.get("url", ""), max_len=300),
            "question_type": e.get("question_type", "fundamentals"),
            "difficulty": e.get("difficulty", "intermediate"),
            "competency": sanitize_untrusted(e.get("competency", "general"), max_len=60),
            "model_answer": sanitize_untrusted(e.get("model_answer", ""), max_len=2000),
            "retrieved": e.get("retrieved") or date.today().isoformat(),
        })
    return bank.import_questions(clean)

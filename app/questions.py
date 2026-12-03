"""Question bank loading, selection, and import.

Selection rules:
- Never repeat a question within a session.
- Respect the requested mix of question types when given.
- Targeted mode prefers weak competencies from history.
- Imported questions are always labelled as practice questions; a question is
  only ever presented as "commonly asked" when multiple independent sources
  support it (>= 2 distinct source URLs) — otherwise it stays a practice question.

The bank loads every data/seed*.json file, so packs can be added as separate
files without touching code.
"""
from __future__ import annotations

import json
import random
import re
import threading
from pathlib import Path
from typing import Any, Optional

from . import config

_SEED_GLOB = "seed*.json"
_LOCK = threading.Lock()

VALID_TYPES = {"technical", "behavioral", "situational", "role_specific", "fundamentals", "hr"}
VALID_DIFFICULTY = {"easy", "intermediate", "advanced"}


class QuestionBank:
    def __init__(self, seed_path: Optional[Path] = None, extra_path: Optional[Path] = None):
        # seed_path may be a single file (tests) or None = load all data/seed*.json
        self.seed_path = seed_path
        self.extra_path = extra_path or (config.DATA_DIR / "imported_questions.json")
        self._packs: list[dict[str, Any]] = []
        self.reload()

    # ---------- loading ----------
    def _seed_files(self) -> list[Path]:
        if self.seed_path is not None:
            return [self.seed_path]
        data_dir = config.ROOT / "data"
        return sorted(data_dir.glob(_SEED_GLOB))

    def reload(self) -> None:
        packs: list[dict[str, Any]] = []
        for seed_file in self._seed_files():
            if not seed_file.exists():
                continue
            try:
                with open(seed_file, "r", encoding="utf-8") as f:
                    packs.extend(json.load(f).get("packs", []))
            except (json.JSONDecodeError, OSError):
                continue  # one bad pack file never breaks the whole bank
        if self.extra_path.exists():
            try:
                with open(self.extra_path, "r", encoding="utf-8") as f:
                    packs.extend(json.load(f).get("packs", []))
            except (json.JSONDecodeError, OSError):
                pass  # never let a corrupt import break the app
        with _LOCK:
            self._packs = packs

    def all_questions(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        with _LOCK:
            for pack in self._packs:
                for q in pack.get("questions", []):
                    q = dict(q)
                    q["pack_id"] = pack.get("pack_id", "")
                    q.setdefault("role_domain", (pack.get("role_domains") or ["general"])[0])
                    q.setdefault("source", {})
                    src = q["source"] or {}
                    q["source_label"] = src.get("label", "Practice question (curated)")
                    q["source_url"] = src.get("url", "") or ""
                    q["source_retrieved"] = src.get("retrieved", "") or ""
                    out.append(q)
        return out

    def by_id(self, qid: str) -> Optional[dict[str, Any]]:
        for q in self.all_questions():
            if q["id"] == qid:
                return q
        return None

    def get_many(self, qids: list[str]) -> list[dict[str, Any]]:
        idx = {q["id"]: q for q in self.all_questions()}
        return [idx[qid] for qid in qids if qid in idx]

    def competencies(self) -> list[str]:
        return sorted({q["competency"] for q in self.all_questions()})

    # ---------- selection ----------
    def select(
        self,
        count: int,
        mode: str = "practice",
        difficulty: Optional[str] = None,
        mix: Optional[dict[str, int]] = None,
        target_competencies: Optional[list[str]] = None,
        role_domain: Optional[str] = None,
        exclude_ids: Optional[set[str]] = None,
        rng: Optional[random.Random] = None,
    ) -> list[dict[str, Any]]:
        """Pick questions honouring mix/competency/difficulty without duplicates."""
        rng = rng or random.Random()
        exclude = set(exclude_ids or ())
        pool = [q for q in self.all_questions() if q["id"] not in exclude]

        if role_domain:
            rd = role_domain.lower()
            role_matched = [
                q for q in pool
                if rd in (q.get("role_domain", "") or "").lower()
                or any(rd in d.lower() for d in _domain_list(q))
            ]
            if role_matched:
                pool = role_matched

        if difficulty:
            diff_pool = [q for q in pool if q.get("difficulty") == difficulty]
            # keep other difficulties as fallback so we can always fill the session
            fallback = [q for q in pool if q.get("difficulty") != difficulty]
        else:
            diff_pool, fallback = pool, []

        def pick_from(candidates: list[dict[str, Any]], n: int, taken: set[str]) -> list[dict[str, Any]]:
            avail = [q for q in candidates if q["id"] not in taken]
            rng.shuffle(avail)
            return avail[:n]

        chosen: list[dict[str, Any]] = []
        taken: set[str] = set()

        # 1) honour the requested mix
        if mix:
            for qtype, n in mix.items():
                if qtype not in VALID_TYPES or n <= 0:
                    continue
                typed = [q for q in diff_pool if q.get("question_type") == qtype]
                picks = pick_from(typed, n, taken)
                if len(picks) < n:  # fall back across difficulty
                    picks += pick_from([q for q in fallback if q.get("question_type") == qtype], n - len(picks), taken | {p["id"] for p in picks})
                chosen.extend(picks)
                taken |= {p["id"] for p in picks}
            chosen = chosen[:count]
            taken = {p["id"] for p in chosen}

        # 2) target weak competencies when asked (targeted practice)
        if target_competencies and len(chosen) < count:
            tc = set(target_competencies)
            weak = [q for q in diff_pool if q.get("competency") in tc and q["id"] not in taken]
            rng.shuffle(weak)
            for q in weak:
                if len(chosen) >= count:
                    break
                chosen.append(q)
                taken.add(q["id"])

        # 3) fill the remainder, preferring the requested difficulty
        if len(chosen) < count:
            more = pick_from(diff_pool, count - len(chosen), taken)
            chosen.extend(more)
            taken |= {p["id"] for p in more}
        if len(chosen) < count:
            more = pick_from(fallback, count - len(chosen), taken)
            chosen.extend(more)

        return chosen[:count]

    def target_competencies_from_weaknesses(self, weaknesses: list[str], limit: int = 4) -> list[str]:
        """Map weak competency tags to competencies that exist in the bank."""
        bank = set(self.competencies())
        out = [w for w in weaknesses if w in bank]
        return out[:limit]

    # ---------- import ----------
    def import_questions(self, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Persist user-imported questions. Returns the stored records.

        Every imported item is labelled a practice question unless >= 2
        distinct source URLs attest the same question text (then it may be
        labelled 'commonly asked (multiple sources)').
        """
        stored: list[dict[str, Any]] = []
        config.ensure_data_dir()
        existing_packs: list[dict[str, Any]] = []
        if self.extra_path.exists():
            try:
                with open(self.extra_path, "r", encoding="utf-8") as f:
                    existing_packs = json.load(f).get("packs", [])
            except (json.JSONDecodeError, OSError):
                existing_packs = []

        imported_pack = None
        for pack in existing_packs:
            if pack.get("pack_id") == "imported":
                imported_pack = pack
                break
        if imported_pack is None:
            imported_pack = {
                "pack_id": "imported",
                "name": "Imported questions",
                "description": "Questions you imported manually or via optional web research. All are unverified practice questions unless marked otherwise.",
                "role_domains": ["general"],
                "questions": [],
            }
            existing_packs.append(imported_pack)

        seen_urls = {q.get("source", {}).get("url", "") for q in imported_pack["questions"]}
        for entry in entries:
            text = (entry.get("question_text") or "").strip()
            if not text:
                continue
            url = (entry.get("url") or "").strip()
            sources = [u for u in entry.get("sources", []) if u]
            all_urls = set(sources) | ({url} if url else set())
            multi = len(all_urls) >= 2
            label = "commonly asked (multiple sources)" if multi else "practice question (imported, unverified frequency)"
            qid = "imp-" + re.sub(r"[^a-z0-9]+", "-", text.lower())[:48].strip("-")
            if any(q["id"] == qid for q in imported_pack["questions"]):
                continue
            record = {
                "id": qid,
                "competency": (entry.get("competency") or "general").strip() or "general",
                "difficulty": entry.get("difficulty") if entry.get("difficulty") in VALID_DIFFICULTY else "intermediate",
                "question_text": text,
                "question_type": entry.get("question_type") if entry.get("question_type") in VALID_TYPES else "fundamentals",
                "expected_key_points": entry.get("expected_key_points") or [],
                "common_misconceptions": [],
                "follow_up": entry.get("follow_up") or "",
                "evaluation_rubric": entry.get("evaluation_rubric")
                or "Evaluate relevance, correctness for the stated role, clarity, and evidence. Accept equivalent correct answers.",
                "model_answer": entry.get("model_answer") or "",
                "source": {
                    "kind": "imported",
                    "label": label,
                    "url": url,
                    "sources": sorted(all_urls),
                    "retrieved": entry.get("retrieved") or "",
                },
            }
            imported_pack["questions"].append(record)
            seen_urls |= all_urls
            stored.append(record)

        with open(self.extra_path, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "packs": existing_packs}, f, ensure_ascii=False, indent=2)
        self.reload()
        return stored


def _domain_list(q: dict[str, Any]) -> list[str]:
    return q.get("role_domains", []) or []


def sanitize_untrusted(text: str, max_len: int = 4000) -> str:
    """Trim untrusted imported/answer text; it is always treated as data."""
    text = text or ""
    text = text.replace("\x00", "")
    return text[:max_len]

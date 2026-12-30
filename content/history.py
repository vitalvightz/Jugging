"""Content history tracking and duplicate/similarity detection.

Reuses the existing SQLite `posts` table (no extra database) to track previous
topics, headlines, formats, and publication dates, flag duplicate or overly
similar content before it enters the approval queue, and allow intentional
revisiting of topics from a different angle.
"""

from __future__ import annotations

import difflib
import re
from typing import Any

STOP_WORDS = frozenset(
    {
        "a", "an", "the", "and", "or", "but", "in", "on", "at", "to", "for",
        "of", "with", "by", "from", "is", "are", "was", "were", "be", "been",
        "being", "it", "its", "this", "that", "these", "those", "you", "your",
        "how", "why", "what", "when", "where", "who", "do", "does", "did",
        "not", "no", "if", "as", "into", "about", "than", "then", "so", "up",
        "out", "over", "under", "just", "more", "most", "can", "will", "vs",
    }
)

DUPLICATE_THRESHOLD = 0.80
SIMILAR_THRESHOLD = 0.50


def normalize_text(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s]+", " ", (text or "").lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def tokenize(text: str) -> set[str]:
    norm = normalize_text(text)
    if not norm:
        return set()
    return {tok for tok in norm.split() if len(tok) > 1 and tok not in STOP_WORDS}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def effective_topic(post: dict[str, Any]) -> str:
    topic = str(post.get("topic") or "").strip()
    if topic:
        return topic
    pillar = str(post.get("pillar") or "").strip()
    if pillar:
        return pillar
    return str(post.get("format") or "").strip()


def similarity_score(candidate: dict[str, Any], existing: dict[str, Any]) -> tuple[float, list[str]]:
    """Return (score in 0..1, human-readable reasons) comparing candidate to an existing post."""
    cand_hook = normalize_text(str(candidate.get("hook") or ""))
    ex_hook = normalize_text(str(existing.get("hook") or ""))
    if not cand_hook or not ex_hook:
        return 0.0, []

    reasons: list[str] = []
    if cand_hook == ex_hook:
        return 1.0, ["Exact headline match"]

    seq_ratio = difflib.SequenceMatcher(None, cand_hook, ex_hook).ratio()
    hook_jaccard = _jaccard(tokenize(cand_hook), tokenize(ex_hook))

    cand_topic = normalize_text(effective_topic(candidate))
    ex_topic = normalize_text(effective_topic(existing))
    topic_jaccard = _jaccard(tokenize(cand_topic), tokenize(ex_topic)) if (cand_topic and ex_topic) else 0.0

    # Primary headline similarity drives detection; shared topic boosts borderline matches.
    headline_score = max(seq_ratio, hook_jaccard)
    score = headline_score
    if topic_jaccard >= 0.6 and headline_score >= 0.35:
        score = min(1.0, headline_score * 0.8 + topic_jaccard * 0.25)
        reasons.append("Same topic")

    if seq_ratio >= 0.72:
        reasons.append("Very similar headline phrasing")
    elif hook_jaccard >= 0.5:
        reasons.append("High headline keyword overlap")

    # Also check first slide headline/body (e.g. Short Reminder metaphors) if present
    cand_slides = candidate.get("slides") or []
    ex_slides = existing.get("slides") or []
    if cand_slides and ex_slides:
        c_s0 = normalize_text(
            f"{cand_slides[0].get('headline') or ''} {cand_slides[0].get('body') or ''}"
        )
        e_s0 = normalize_text(
            f"{ex_slides[0].get('headline') or ''} {ex_slides[0].get('body') or ''}"
        )
        if c_s0 and e_s0:
            if c_s0 == e_s0:
                score = max(score, 0.92)
                if "Exact cover slide headline match" not in reasons:
                    reasons.append("Exact cover slide headline match")
            else:
                s0_sim = max(
                    difflib.SequenceMatcher(None, c_s0, e_s0).ratio(),
                    _jaccard(tokenize(c_s0), tokenize(e_s0)),
                )
                if s0_sim > score:
                    score = s0_sim
                    reasons.append("Similar slide message or headline")

    if not reasons and score >= SIMILAR_THRESHOLD:
        reasons.append("Overlapping headline keywords")

    return round(score, 3), reasons


def find_similar_posts(
    candidate: dict[str, Any],
    existing_posts: list[dict[str, Any]],
    *,
    exclude_content_id: str | None = None,
    min_score: float = SIMILAR_THRESHOLD,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Return ranked duplicate/similar matches from existing content history."""
    matches: list[dict[str, Any]] = []
    for ex in existing_posts:
        cid = ex.get("content_id")
        if exclude_content_id and cid == exclude_content_id:
            continue
        # Skip rejected posts so discarded ideas don't block improved versions.
        if ex.get("status") == "rejected":
            continue
        score, reasons = similarity_score(candidate, ex)
        if score >= min_score:
            level = "duplicate" if score >= DUPLICATE_THRESHOLD else "similar"
            matches.append(
                {
                    "content_id": cid,
                    "hook": ex.get("hook") or "",
                    "topic": effective_topic(ex),
                    "format": ex.get("format") or "",
                    "post_type": ex.get("post_type") or "",
                    "status": ex.get("status") or "",
                    "publish_timestamp": ex.get("publish_timestamp"),
                    "score": score,
                    "level": level,
                    "reasons": reasons,
                }
            )
    matches.sort(key=lambda m: m["score"], reverse=True)
    return matches[:limit]

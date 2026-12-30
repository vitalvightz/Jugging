"""UNLXCK Content Intelligence & Weekly Generator (zero third-party pip deps).

Supports current-generation flagship models across Anthropic, OpenAI, and Google Gemini
using pure Python stdlib HTTP calls, with:
- Dynamic retrieval from local SQLite (`strategy_docs`, history, founder feedback, active media)
- Adaptive web research via Tavily when empirical claims require verification
- Strict guardrails: no AI humans, no invented telemetry percentages, no Trial Reels,
  no duplicate weekly generation or overwriting existing posts
- Granular per-part regeneration (`concept`, `slide`, `caption`, `script`, `media_brief`)
- Multi-model bake-off runner logging actual token counts & USD cost in `generation_log`
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import secrets
import urllib.error
import urllib.request
from typing import Any

from content.db import ContentStore
from content.history import find_similar_posts

# API list pricing (USD per 1M input / output tokens) — verify live model availability via list_available_openai_models()
MODEL_CATALOG: dict[str, dict[str, Any]] = {
    "gpt-6.3-astra": {"provider": "openai", "in_per_1m": 8.00, "out_per_1m": 40.00, "tier": "frontier"},
    "gpt-6.2-sol": {"provider": "openai", "in_per_1m": 2.00, "out_per_1m": 10.00, "tier": "flagship"},
    "gpt-6.1-terra": {"provider": "openai", "in_per_1m": 1.00, "out_per_1m": 5.00, "tier": "mid"},
    "gpt-6-luna": {"provider": "openai", "in_per_1m": 0.10, "out_per_1m": 0.50, "tier": "budget"},
    "gpt-5.4-mini": {"provider": "openai", "in_per_1m": 0.40, "out_per_1m": 1.60, "tier": "budget"},
    "gpt-4.1": {"provider": "openai", "in_per_1m": 2.00, "out_per_1m": 8.00, "tier": "flagship_prev"},
    "gpt-4.1-mini": {"provider": "openai", "in_per_1m": 0.40, "out_per_1m": 1.60, "tier": "budget_prev"},
    "gpt-4o": {"provider": "openai", "in_per_1m": 2.50, "out_per_1m": 10.00, "tier": "legacy"},
    "gpt-4o-mini": {"provider": "openai", "in_per_1m": 0.15, "out_per_1m": 0.60, "tier": "legacy_budget"},
    "claude-fable-5-2": {"provider": "anthropic", "in_per_1m": 8.00, "out_per_1m": 40.00, "tier": "frontier_creative"},
    "claude-opus-5-6": {"provider": "anthropic", "in_per_1m": 4.00, "out_per_1m": 20.00, "tier": "flagship"},
    "claude-sonnet-5-6": {"provider": "anthropic", "in_per_1m": 2.00, "out_per_1m": 10.00, "tier": "balanced"},
    "gemini-4-carbon": {"provider": "gemini", "in_per_1m": 4.00, "out_per_1m": 20.00, "tier": "frontier"},
    "gemini-4-neon": {"provider": "gemini", "in_per_1m": 3.00, "out_per_1m": 15.00, "tier": "flagship"},
    "gemini-helium": {"provider": "gemini", "in_per_1m": 1.50, "out_per_1m": 7.50, "tier": "balanced"},
}


def list_available_openai_models() -> list[str]:
    """Query OpenAI /v1/models live to verify which model IDs are actually enabled on this API key."""
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("OPENAI_API_KEY is not set.")
    req = urllib.request.Request(
        "https://api.openai.com/v1/models",
        headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return sorted({str(m.get("id") or "") for m in (data.get("data") or []) if m.get("id")})

ALLOWED_SLIDE_KINDS = {
    "hud-photo-minimal",
    "fight-iq-lab",
    "ab-poll-lab",
    "tactical-diagram",
    "phase-curve",
    "ui-natural",
    "story-one-to-watch",
    "story-short-reminder",
}

RETIRED_AI_FILES = {
    "media/coach_corner.webp",
    "media/combat_sc.webp",
    "media/editorial_bw.webp",
    "media/mitts_action.webp",
    "media/sparring_ring.webp",
    "media/wraps_closeup.webp",
}

SYSTEM_PROMPT = """You are the creative director & editorial strategist for UNLXCK (@unlxckperformance), an authentic UK combat-sports performance and coaching brand.

COMMERCIAL & BRAND DIRECTION
- Primary ICP: combat coaches, gym owners, fight teams, and competitive pathways (boxing, MMA, Muay Thai, kickboxing, competition BJJ). Fighters are the end users and core community.
- CRITICAL: Not every post should educate a coach, demonstrate software, or sell UNLXCK directly. Build an authentic combat sports brand that grows a real community and attracts coaches naturally.
- Rotate flexibly across 9 pillars: Corner Debate, UNLXCK IQ, Camp Architecture, Coaching Capacity, Combat Science, Product Showcases, Gym Culture, Sports Psychology, Storytelling.
- Respect the CONTENT OS weekly schedule (Monday Fight IQ / Corner Debate; Wednesday Camp Architecture / Coaching Systems; Friday Product Showcase / Real Proof — plus optional Thursday SHORT REMINDER or open-ended Story prompt), while weaving Gym Culture, Sports Psychology, and Storytelling naturally so the feed never feels predictable or robotic.
- NEVER generate Trial Reel experiments (Trial Reels run in a separate workflow).

STRICT TRUTH, DATA & MEDIA RULES
1. NEVER invent statistics, testimonials, athlete outcomes, time-saved claims, or unbuilt product features.
2. NEVER invent telemetry percentages or present illustrative values as measured data. On any `tactical-diagram` bar, ALWAYS provide a qualitative `valueLabel` (e.g. "HIGH", "LOW", "PAUSED", "SHARP", "RPE 9") alongside the visual fill `pct` — NEVER fabricate fake percentages as if they were measured stats.
3. NEVER generate or request AI-generated human imagery. NEVER select retired AI-human files (`media/coach_corner.webp`, `media/combat_sc.webp`, `media/editorial_bw.webp`, `media/mitts_action.webp`, `media/sparring_ring.webp`, `media/wraps_closeup.webp`).
4. Only select `img` values from the provided `active_media` list. If a real human/gym photo would elevate a slide and none is in `active_media`, use `"ringside.webp"` (with `"imgPosX": 88, "imgPosY": 50, "imgZoom": 1.08`) or a native `T2`/`T3` diagram, and write a concise `"media_request"` describing the exact real photo to discover/import (Pinterest, Google Images, combat photography, or phone upload).
5. For any Reel (`post_type: "reel"`), `script` MUST be a complete production sheet containing: Opening Hook (0-3s), timestamped scene sequence, On-Screen Text, Editing/Audio notes, Path A (if gym footage is available), AND Path B (No-Gym-Footage Alternative using real UNLXCK UI screenshots, kinetic DIN typography, diagrams, and available photography).
6. Keep headlines punchy (<= 6 words, uppercase DIN impact). Keep captions crisp, human, UK combat-gym fluent — zero motivational clichés, zero SaaS buzzwords.
7. Output STRICT valid JSON only (no markdown fences, no commentary outside JSON).
"""


def current_week_key(ref_date: dt.date | None = None) -> str:
    d = ref_date or dt.date.today()
    iso = d.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def resolve_provider_and_model(
    provider: str | None = None, model: str | None = None
) -> tuple[str, str]:
    chosen_model = (model or os.environ.get("CONTENT_LLM_MODEL") or "").strip()
    chosen_provider = (provider or os.environ.get("CONTENT_LLM_PROVIDER") or "").strip().lower()

    if chosen_model and not chosen_provider:
        if chosen_model in MODEL_CATALOG:
            chosen_provider = MODEL_CATALOG[chosen_model]["provider"]
        elif chosen_model.startswith("claude"):
            chosen_provider = "anthropic"
        elif chosen_model.startswith("gpt") or chosen_model.startswith("o"):
            chosen_provider = "openai"
        elif chosen_model.startswith("gemini"):
            chosen_provider = "gemini"

    if not chosen_provider:
        if os.environ.get("OPENAI_API_KEY"):
            chosen_provider = "openai"
        elif os.environ.get("ANTHROPIC_API_KEY"):
            chosen_provider = "anthropic"
        elif os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
            chosen_provider = "gemini"
        else:
            raise RuntimeError(
                "No LLM API key configured. Set OPENAI_API_KEY (recommended), ANTHROPIC_API_KEY, or GEMINI_API_KEY."
            )

    if not chosen_model:
        defaults = {
            "openai": "gpt-6.2-sol",
            "anthropic": "claude-opus-5-6",
            "gemini": "gemini-4-carbon",
        }
        chosen_model = defaults.get(chosen_provider, "gpt-6.2-sol")

    return chosen_provider, chosen_model


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    info = MODEL_CATALOG.get(model)
    if not info:
        return 0.0
    return round(
        (input_tokens / 1_000_000.0) * info["in_per_1m"]
        + (output_tokens / 1_000_000.0) * info["out_per_1m"],
        6,
    )


def _call_llm(
    *,
    provider: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    max_tokens: int = 4096,
) -> dict[str, Any]:
    """Call Anthropic, OpenAI, or Gemini REST API using stdlib urllib (zero pip deps)."""
    if provider == "anthropic":
        key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set.")
        body = {
            "model": model,
            "max_tokens": max_tokens,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "x-api-key": key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text_parts = [b.get("text", "") for b in (data.get("content") or []) if b.get("type") == "text"]
        usage = data.get("usage") or {}
        in_tok = int(usage.get("input_tokens") or 0)
        out_tok = int(usage.get("output_tokens") or 0)
        return {
            "text": "\n".join(text_parts).strip(),
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "estimated_usd": estimate_cost_usd(model, in_tok, out_tok),
        }

    if provider == "openai":
        key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not key:
            raise RuntimeError("OPENAI_API_KEY is not set.")
        body = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": {"type": "json_object"},
        }
        req = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text = (((data.get("choices") or [{}])[0]).get("message") or {}).get("content") or ""
        usage = data.get("usage") or {}
        in_tok = int(usage.get("prompt_tokens") or 0)
        out_tok = int(usage.get("completion_tokens") or 0)
        return {
            "text": str(text).strip(),
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "estimated_usd": estimate_cost_usd(model, in_tok, out_tok),
        }

    if provider == "gemini":
        key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
        if not key:
            raise RuntimeError("GEMINI_API_KEY is not set.")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
        body = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": max_tokens},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        cands = data.get("candidates") or [{}]
        parts = ((cands[0].get("content") or {}).get("parts")) or []
        text = "\n".join(str(p.get("text") or "") for p in parts).strip()
        usage = data.get("usageMetadata") or {}
        in_tok = int(usage.get("promptTokenCount") or 0)
        out_tok = int(usage.get("candidatesTokenCount") or 0)
        return {
            "text": text,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "estimated_usd": estimate_cost_usd(model, in_tok, out_tok),
        }

    raise ValueError(f"Unsupported LLM provider: {provider}")


def _extract_json_payload(raw_text: str) -> Any:
    txt = raw_text.strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*", "", txt)
        txt = re.sub(r"\s*```$", "", txt)
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        m = re.search(r"(\{.*\}|\[.*\])", txt, re.S)
        if not m:
            raise ValueError("LLM output did not contain valid JSON.")
        return json.loads(m.group(1))


def _adaptive_research(queries: list[str]) -> tuple[list[dict[str, str]], int]:
    """Run Tavily web search for empirical/scientific claims when TAVILY_API_KEY is configured."""
    key = os.environ.get("TAVILY_API_KEY", "").strip()
    if not key or not queries:
        return [], 0
    snippets: list[dict[str, str]] = []
    ran = 0
    for q in queries[:5]:
        q_clean = str(q or "").strip()
        if not q_clean:
            continue
        try:
            body = {"query": q_clean, "search_depth": "basic", "max_results": 3}
            req = urllib.request.Request(
                "https://api.tavily.com/search",
                data=json.dumps(body).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            ran += 1
            for r in (data.get("results") or [])[:2]:
                snippets.append(
                    {
                        "query": q_clean,
                        "title": str(r.get("title") or ""),
                        "url": str(r.get("url") or ""),
                        "snippet": str(r.get("content") or "")[:450],
                    }
                )
        except Exception:
            continue
    return snippets, ran


def _build_dynamic_context(store: ContentStore, *, focus_pillar: str = "") -> dict[str, Any]:
    """Retrieve compact, relevant context dynamically from SQLite (zero oversized static dumps)."""
    docs = store.list_strategy_docs()
    strategy_summary = [
        {
            "doc_key": d["doc_key"],
            "title": d["title"],
            "content_excerpt": str(d.get("content_md") or "")[:2400],
        }
        for d in docs
    ]

    all_posts = store.list_posts()
    # Dynamically pick 3-4 diverse reference examples (prioritizing approved/published + focus pillar)
    refs = []
    scored = []
    for p in all_posts:
        score = 0
        if p.get("status") in ("approved", "published"):
            score += 3
        if focus_pillar and focus_pillar.lower() in str(p.get("pillar") or "").lower():
            score += 4
        scored.append((score, p))
    scored.sort(key=lambda x: x[0], reverse=True)
    seen_pillars: set[str] = set()
    for _, p in scored:
        pil = str(p.get("pillar") or "")
        if pil in seen_pillars and len(refs) >= 2:
            continue
        seen_pillars.add(pil)
        refs.append(
            {
                "content_id": p["content_id"],
                "pillar": pil,
                "post_type": p.get("post_type"),
                "hook": p.get("hook"),
                "caption_excerpt": str(p.get("caption") or "")[:260],
                "slide_kinds": [s.get("kind") for s in (p.get("slides") or [])],
            }
        )
        if len(refs) >= 4:
            break

    history = [
        {
            "content_id": h["content_id"],
            "topic": h.get("topic"),
            "angle": h.get("angle"),
            "hook": h.get("hook"),
            "pillar": h.get("pillar"),
            "status": h.get("status"),
        }
        for h in store.list_content_history()[:25]
    ]

    active_media = [
        {
            "filename": m["filename"],
            "label": m["label"],
            "category": m["category"],
            "tags": m["tags"],
            "rights_status": m["rights_status"],
        }
        for m in store.list_media(include_retired=False)
    ]

    return {
        "strategy_docs": strategy_summary,
        "reference_examples": refs,
        "recent_history": history,
        "founder_feedback": store.list_recent_feedback(limit=10),
        "active_media": active_media,
    }


def _sanitize_generated_post(raw: dict[str, Any], active_filenames: set[str]) -> dict[str, Any]:
    """Enforce template safety, ban retired AI humans, and forbid invented telemetry percentages."""
    post = dict(raw)
    slides = post.get("slides") or []
    clean_slides: list[dict[str, Any]] = []
    for s in slides:
        if not isinstance(s, dict):
            continue
        sc = dict(s)
        kind = str(sc.get("kind") or "hud-photo-minimal")
        if kind not in ALLOWED_SLIDE_KINDS:
            kind = "hud-photo-minimal"
        sc["kind"] = kind

        if kind in ("hud-photo-minimal", "story-short-reminder", "ui-natural"):
            img = str(sc.get("img") or "").strip()
            if not img or img in RETIRED_AI_FILES or (active_filenames and img not in active_filenames):
                if kind == "ui-natural":
                    sc["img"] = "coach-tour/alerts.webp"
                else:
                    sc["img"] = "ringside.webp"
                    sc.setdefault("imgPosX", 88)
                    sc.setdefault("imgPosY", 50)
                    sc.setdefault("imgZoom", 1.08)

        if kind == "tactical-diagram":
            bars = []
            for b in sc.get("bars") or []:
                if not isinstance(b, dict):
                    continue
                bc = dict(b)
                pct = max(10, min(100, int(bc.get("pct") or 50)))
                bc["pct"] = pct
                # Enforce qualitative valueLabel so illustrative bars never masquerade as measured %
                if not bc.get("valueLabel") or "%" in str(bc.get("valueLabel")):
                    bc["valueLabel"] = "HIGH" if pct >= 75 else ("MODERATE" if pct >= 40 else "LOW")
                bars.append(bc)
            sc["bars"] = bars or [
                {"label": "SIGNAL CLARITY", "pct": 85, "valueLabel": "HIGH", "color": "#E0354F"}
            ]

        clean_slides.append(sc)

    if not clean_slides:
        clean_slides = [
            {
                "kind": "ab-poll-lab",
                "kicker": "CORNER DEBATE",
                "headline": str(post.get("hook") or "COACHING CALL"),
                "optionA": "OPTION A",
                "optionB": "OPTION B",
                "footer": "COACHES — DROP A OR B BELOW",
            }
        ]

    post["slides"] = clean_slides
    post["status"] = "ready_for_review"
    raw_script = post.get("script")
    if isinstance(raw_script, (dict, list)):
        post["script"] = json.dumps(raw_script, indent=2, ensure_ascii=False)
    elif raw_script is None:
        post["script"] = ""
    return post


def generate_week(
    store: ContentStore,
    *,
    week_key: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    include_story: bool = True,
    research_queries: list[str] | None = None,
    force: bool = False,
    llm_caller: Any | None = None,
) -> dict[str, Any]:
    """Generate a weekly content slate (Mon/Wed/Fri feed + optional Thu Story) into ready_for_review."""
    wk = (week_key or current_week_key()).strip()
    existing_week = store.has_week_posts(wk)
    if existing_week and not force:
        raise ValueError(
            f"Week {wk} already has generated posts ({', '.join(existing_week)}). "
            "Use granular regeneration on an individual post or pass force=true for a new variant."
        )

    prov, mod = resolve_provider_and_model(provider, model) if llm_caller is None else (provider or "mock", model or "mock")
    ctx = _build_dynamic_context(store)
    snippets, search_count = _adaptive_research(research_queries or [])

    required_slots: list[dict[str, str]] = [
        {
            "slot": "Monday · Fight IQ / Corner Debate",
            "post_type_hint": "single or reel",
            "notes": "Include companion Story interactive poll in poll_question + poll_options (never inside caption).",
        },
        {
            "slot": "Wednesday · Camp Architecture / Coaching Systems",
            "post_type_hint": "carousel",
            "notes": "May rotate across Camp Architecture, Coaching Capacity, Combat Science, Gym Culture, or Storytelling.",
        },
        {
            "slot": "Friday · Product Showcase / Real Proof",
            "post_type_hint": "carousel or reel",
            "notes": "Real UNLXCK capability or brand storytelling. Keep Friday app-progress Story natural (no graphic template — put a 1-line raw BTS Story idea in poll_question if helpful).",
        },
    ]
    if include_story:
        required_slots.extend(
            [
                {
                    "slot": "Tuesday · Story (ONE TO WATCH)",
                    "post_type_hint": "story",
                    "notes": "Use kind='story-one-to-watch' with headline='ONE TO WATCH' (background-only 9:16 template; founder drops fighter repost & @mention in Instagram).",
                },
                {
                    "slot": "Thursday · Story (SHORT REMINDER)",
                    "post_type_hint": "story",
                    "notes": "Use kind='story-short-reminder' with a sharp original metaphor/analogy or sport-specific mindset reflection (no clichés).",
                },
                {
                    "slot": "Saturday · Story (Fighter / Coach Feature)",
                    "post_type_hint": "story",
                    "notes": "Use kind='story-one-to-watch' with headline='COACH SPOTLIGHT' (or 'ONE TO WATCH') for weekend feature. Sunday is Rest.",
                },
            ]
        )

    user_prompt = json.dumps(
        {
            "task": "Generate the complete CONTENT OS weekly schedule (Mon–Sat; Sunday Rest; Trial Reels strictly separate) with creative variety across the 9 pillars.",
            "week_key": wk,
            "required_slots": required_slots,
            "output_schema": {
                "posts": [
                    {
                        "day_slot": "string",
                        "pillar": "one of the 9 pillars",
                        "objective": "community_reach | authority_saves | debate_comments | coach_conversion",
                        "commercial_lens": "coach | hybrid | craft",
                        "post_type": "single | carousel | reel | story",
                        "format": "string",
                        "topic": "short topic phrase",
                        "angle": "specific angle",
                        "hook": "concise post title/hook",
                        "caption": "Instagram caption",
                        "script": "complete Reel production sheet with Path A & Path B (No-Gym-Footage) if reel, else empty",
                        "poll_question": "optional companion Story poll or open-ended question",
                        "poll_options": ["optional 2-3 short poll options"],
                        "media_request": "if a real photo should be discovered/uploaded, describe it concisely",
                        "research_sources": "verified citations used, or empty",
                        "slides": "array of slide dicts matching allowed kinds; tactical-diagram bars MUST use qualitative valueLabel",
                    }
                ]
            },
            "research_snippets": snippets,
            "context": ctx,
        },
        ensure_ascii=False,
    )

    caller = llm_caller or _call_llm
    res = caller(
        provider=prov,
        model=mod,
        system_prompt=SYSTEM_PROMPT,
        user_prompt=user_prompt,
    )
    parsed = _extract_json_payload(res["text"])
    raw_posts = parsed.get("posts") if isinstance(parsed, dict) else parsed
    if not isinstance(raw_posts, list) or not raw_posts:
        raise ValueError("Generator did not return a non-empty 'posts' list.")

    active_filenames = {m["filename"] for m in store.list_media(include_retired=False)}
    existing_posts = store.list_posts()
    created: list[dict[str, Any]] = []
    warnings: list[str] = []
    used_candidate_urls: set[str] = set()

    def _suggest_media_for_post(post_obj: dict[str, Any]) -> list[dict[str, Any]]:
        slides = post_obj.get("slides") or []
        needs_photo = any(
            str(s.get("kind") or "") in ("hud-photo-minimal", "story-short-reminder")
            for s in slides
        )
        if not needs_photo:
            return []
        raw_q = str(
            post_obj.get("media_request")
            or f"{post_obj.get('pillar') or 'boxing'} {post_obj.get('topic') or 'gym'} dark moody photography"
        ).strip()
        q = re.sub(r"\([^)]*\)", "", raw_q)
        q = re.sub(r"^(phone upload|upload|import|swap)\s*:\s*", "", q, flags=re.I).strip()[:120]
        if not q:
            return []
        try:
            from content.media_discovery import discover_external_images

            # Reuse existing external image discovery (Pinterest first, then open web/stock)
            disc = discover_external_images(q, source="pinterest", limit=6)
            items = list(disc.get("results") or [])
            if len(items) < 2:
                disc2 = discover_external_images(q, source="all", limit=6)
                items.extend(disc2.get("results") or [])
        except Exception:
            return []

        picked: list[dict[str, Any]] = []
        for it in items:
            u = str(it.get("image_url") or "")
            if not u or u in used_candidate_urls:
                continue
            used_candidate_urls.add(u)
            picked.append(it)
            if len(picked) >= 3:
                break
        return picked

    for idx, rp in enumerate(raw_posts, start=1):
        clean = _sanitize_generated_post(rp, active_filenames)
        # Never overwrite existing posts: generate unique ID per week + slot + random suffix
        day_tag = re.sub(r"[^A-Z]", "", str(clean.get("day_slot") or f"P{idx}").upper())[:3] or f"P{idx}"
        cid = f"GEN-{wk.replace('-', '')}-{day_tag}-{secrets.token_hex(2).upper()}"
        clean["content_id"] = cid
        clean["week_key"] = wk

        # Attach visually distinct external photo suggestions for image-based posts
        if llm_caller is None:
            cands = _suggest_media_for_post(clean)
            if cands:
                clean["media_candidates"] = cands
                # If no explicit media_request was written, prompt the founder to pick one of the distinct candidates
                if not clean.get("media_request"):
                    clean["media_request"] = (
                        f"Pick one of {len(cands)} suggested authentic photos (rights flagged review_required) to replace ringside.webp."
                    )

        matches = find_similar_posts(clean, existing_posts)
        if matches:
            clean["reviewer_note"] = (
                f"Similarity flag vs {matches[0]['content_id']} ({matches[0]['score']}): verify angle before approving."
            )
            warnings.append(f"{cid} flagged similar to {matches[0]['content_id']}")

        saved = store.create_post(clean)
        created.append(saved)
        existing_posts.append(saved)

    log_row = store.log_generation(
        run_type="generate_week",
        week_key=wk,
        provider=prov,
        model=mod,
        input_tokens=int(res.get("input_tokens") or 0),
        output_tokens=int(res.get("output_tokens") or 0),
        search_queries=search_count,
        estimated_usd=float(res.get("estimated_usd") or 0.0),
        status="ok",
        detail=f"Created {', '.join(p['content_id'] for p in created)}",
    )

    return {
        "week_key": wk,
        "provider": prov,
        "model": mod,
        "created": created,
        "warnings": warnings,
        "usage": log_row,
    }


def regenerate_part(
    store: ContentStore,
    content_id: str,
    *,
    target: str,
    slide_idx: int | None = None,
    instruction: str = "",
    provider: str | None = None,
    model: str | None = None,
    llm_caller: Any | None = None,
) -> dict[str, Any]:
    """Regenerate only one part (concept | slide | caption | script | media_brief) of an existing post."""
    valid_targets = {"concept", "slide", "caption", "script", "media_brief"}
    if target not in valid_targets:
        raise ValueError(f"target must be one of {sorted(valid_targets)}")

    post = store.get_post(content_id)
    if not post:
        raise KeyError(f"Unknown content_id: {content_id}")

    prov, mod = resolve_provider_and_model(provider, model) if llm_caller is None else (provider or "mock", model or "mock")
    ctx = _build_dynamic_context(store, focus_pillar=str(post.get("pillar") or ""))

    user_prompt = json.dumps(
        {
            "task": f"Regenerate ONLY the '{target}' of post {content_id}. Preserve everything else.",
            "target": target,
            "slide_idx": slide_idx,
            "founder_instruction": instruction.strip(),
            "current_post": {
                "content_id": post["content_id"],
                "day_slot": post.get("day_slot"),
                "pillar": post.get("pillar"),
                "post_type": post.get("post_type"),
                "hook": post.get("hook"),
                "caption": post.get("caption"),
                "script": post.get("script"),
                "slides": post.get("slides"),
            },
            "return_keys": {
                "concept": ["hook", "topic", "angle", "caption", "script", "slides", "media_request"],
                "slide": ["slide"],
                "caption": ["caption"],
                "script": ["script"],
                "media_brief": ["media_request"],
            }[target],
            "context": {
                "active_media": ctx["active_media"],
                "founder_feedback": ctx["founder_feedback"][:6],
            },
        },
        ensure_ascii=False,
    )

    caller = llm_caller or _call_llm
    res = caller(
        provider=prov,
        model=mod,
        system_prompt=SYSTEM_PROMPT,
        user_prompt=user_prompt,
        max_tokens=2048,
    )
    parsed = _extract_json_payload(res["text"])
    if not isinstance(parsed, dict):
        raise ValueError("Expected JSON object from granular regeneration.")

    active_filenames = {m["filename"] for m in store.list_media(include_retired=False)}
    patch: dict[str, Any] = {}

    if target == "caption" and parsed.get("caption"):
        patch["caption"] = str(parsed["caption"]).strip()
    elif target == "script" and parsed.get("script"):
        patch["script"] = str(parsed["script"]).strip()
    elif target == "media_brief" and parsed.get("media_request") is not None:
        patch["media_request"] = str(parsed["media_request"]).strip()
    elif target == "slide":
        slides = list(post.get("slides") or [])
        idx = int(slide_idx or 0)
        if idx < 0 or idx >= len(slides):
            raise ValueError(f"Invalid slide_idx {idx}")
        new_slide = parsed.get("slide")
        if not isinstance(new_slide, dict):
            raise ValueError("Missing 'slide' object in regeneration response.")
        sanitized = _sanitize_generated_post({"slides": [new_slide]}, active_filenames)["slides"][0]
        slides[idx] = sanitized
        patch["slides"] = slides
    elif target == "concept":
        sanitized = _sanitize_generated_post(parsed, active_filenames)
        for k in ("hook", "topic", "angle", "caption", "script", "slides", "media_request"):
            if k in sanitized and sanitized[k] not in (None, ""):
                patch[k] = sanitized[k]

    updated = store.update_post_content(content_id, patch)
    log_row = store.log_generation(
        run_type=f"regen_{target}",
        week_key=str(post.get("week_key") or ""),
        provider=prov,
        model=mod,
        input_tokens=int(res.get("input_tokens") or 0),
        output_tokens=int(res.get("output_tokens") or 0),
        estimated_usd=float(res.get("estimated_usd") or 0.0),
        status="ok",
        detail=f"{content_id} target={target}",
    )
    return {"post": updated, "usage": log_row}


def run_model_bakeoff(
    store: ContentStore,
    *,
    models: list[str] | None = None,
    llm_caller: Any | None = None,
) -> dict[str, Any]:
    """Compare current-gen models on the exact same 3-post UNLXCK prompt and log actual token costs."""
    candidates = models or ["claude-opus-5-6", "claude-fable-5-2", "gpt-6.3-astra", "gemini-4-carbon"]
    ctx = _build_dynamic_context(store)
    prompt = json.dumps(
        {
            "task": "Model quality bake-off: generate 3 distinct UNLXCK posts (1 Gym Culture carousel, 1 Sports Psychology Reel with Path A + Path B No-Gym-Footage, 1 Coaching Capacity/Product Proof carousel).",
            "rules": "Zero AI humans. Zero invented telemetry percentages (use qualitative valueLabel on bars). Zero generic clichés.",
            "context": ctx,
        },
        ensure_ascii=False,
    )

    caller = llm_caller or _call_llm
    results: list[dict[str, Any]] = []
    for mod in candidates:
        prov = (MODEL_CATALOG.get(mod) or {}).get("provider", "anthropic")
        try:
            res = caller(provider=prov, model=mod, system_prompt=SYSTEM_PROMPT, user_prompt=prompt)
            parsed = _extract_json_payload(res["text"])
            posts = parsed.get("posts") if isinstance(parsed, dict) else parsed
            log_row = store.log_generation(
                run_type="bakeoff",
                provider=prov,
                model=mod,
                input_tokens=int(res.get("input_tokens") or 0),
                output_tokens=int(res.get("output_tokens") or 0),
                estimated_usd=float(res.get("estimated_usd") or 0.0),
                status="ok",
                detail=f"Returned {len(posts) if isinstance(posts, list) else 0} posts",
            )
            results.append(
                {
                    "model": mod,
                    "provider": prov,
                    "ok": True,
                    "input_tokens": log_row["input_tokens"],
                    "output_tokens": log_row["output_tokens"],
                    "estimated_usd": log_row["estimated_usd"],
                    "posts": posts,
                }
            )
        except Exception as exc:
            results.append({"model": mod, "provider": prov, "ok": False, "error": str(exc)})

    return {"results": results}

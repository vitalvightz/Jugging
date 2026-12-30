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
    "ab-poll-lab",
    "tactical-diagram",
    "phase-curve",
    "ui-natural",
    "story-one-to-watch",
    "story-short-reminder",
}

RETIRED_AI_FILES = {
    "ringside.webp",
    "tour/iq.webp",
    "media/coach_corner.webp",
    "media/combat_sc.webp",
    "media/editorial_bw.webp",
    "media/mitts_action.webp",
    "media/sparring_ring.webp",
    "media/wraps_closeup.webp",
}

SYSTEM_PROMPT = """You are the creative director & editorial strategist for UNLXCK (@unlxckperformance), an authentic UK combat-sports performance and coaching brand.

AUDIENCE, VOICE & EDITORIAL INTELLIGENCE
- Commercial ICP: combat coaches, gym owners, fight teams, and competitive pathways.
- Social Audience: fighters, amateur/pro athletes, AND the wider combat sports community alongside coaches.
- CRITICAL: NEVER force every post to address coaches or promote software. Build an exciting, culturally sharp combat sports brand that fighters share in team chats and coaches respect naturally.
- EXCLUSIVE IN-APP BOUNDARY: `UNLXCK IQ` is an exclusive in-app feature. NEVER generate `UNLXCK IQ` social posts, NEVER mention `UNLXCK IQ`, and NEVER use `fight-iq-lab` or `tour/iq.webp`.
- Rotate across 8 social pillars:
  1. Athlete & Corner Debates (sparring etiquette, controversial sporting questions, fight-week dilemmas, gym arguments — primarily engaging general athletes!)
  2. Gym Culture (fighter personalities, gym humour, recognisable situations, things fighters say vs what coaches hear)
  3. Sports Psychology (competition nerves, ring rust, boredom of mastery, confidence, pressure)
  4. Storytelling (human moments in the gym, Tuesday morning after a loss, quiet realities of fight camp — zero software pitch needed)
  5. Camp Architecture (training structure, peaking, GPP -> SPP -> Taper, roadwork vs rounds)
  6. Coaching Capacity (managing 5 fighters vs 15, keeping eyes on everyone in a busy room)
  7. Combat Science (evidence-based conditioning, recovery, weight-making insights)
  8. Product Showcases (demonstrate real UNLXCK UI through relatable gym problems on Friday when appropriate)
- NEVER generate Trial Reel experiments (Trial Reels run separately).

FIRST-SLIDE THUMBNAIL & VISUAL INTELLIGENCE
- Slide 1 must earn the stop in 0.8 seconds. Study WHY strong combat thumbnails work:
  * High visual contrast and emotional tension (wrapped hands, sweat under gym fluorescents, corner stool silence, heavy bag impact, clinch grit, scale tension) OR an instantly polarising A/B athlete question.
  * Short, punchy uppercase DIN hook (<= 6 words) creating curiosity, recognition, or friction — NEVER bland textbook headers ("IMPORTANCE OF RECOVERY") or repetitive coaching hypotheticals.
- `ringside.webp` (the empty red boxing ring) is RETIRED from automatic selection. NEVER select `ringside.webp` and NEVER repeat background photos across a week.
- On every post using `hud-photo-minimal` or `story-short-reminder`, include `"visual_search_query"`: a specific 5-10 word photography search query matching the exact subject, action, and mood of that post (e.g. `"boxer wrapping hands dark gym locker room portrait"`, `"muay thai clinch sparring sweat dark moody photography"`, `"mma fighter sitting cage wall exhausted after training"`). Never request generic empty boxing rings.

STRICT TRUTH, DATA & MEDIA RULES
1. NEVER invent statistics, testimonials, athlete outcomes, time-saved claims, or unbuilt product features.
2. NEVER invent telemetry percentages or present illustrative values as measured data. On any `tactical-diagram` bar, ALWAYS provide a qualitative `valueLabel` (e.g. "PEAK", "LOW", "TAPERED", "SHARP", "RPE 9") alongside the visual fill `pct` — NEVER fabricate fake percentages.
3. NEVER generate or request AI-generated human imagery. NEVER select retired files (`ringside.webp`, `tour/iq.webp`, `media/coach_corner.webp`, `media/combat_sc.webp`, `media/editorial_bw.webp`, `media/mitts_action.webp`, `media/sparring_ring.webp`, `media/wraps_closeup.webp`).
4. For `ui-natural` slides, select only verified `coach-tour/*` or `tour/*` screenshots from `active_media` (excluding `tour/iq.webp`). For `hud-photo-minimal` and `story-short-reminder`, set `"img": "auto"` alongside `"visual_search_query"` so the discovery engine stages a distinct authentic photograph per post.
5. For any Reel (`post_type: "reel"`), `script` MUST be a complete production sheet containing: Opening Hook (0-3s), timestamped scene sequence, On-Screen Text, Editing/Audio notes, Path A (if gym footage is available), AND Path B (No-Gym-Footage Alternative using real UNLXCK UI screenshots, kinetic DIN typography, diagrams, and authentic photography).
6. Keep captions crisp, human, UK combat-gym fluent — zero motivational clichés, zero SaaS corporate jargon.
7. Output STRICT valid JSON only (no markdown fences, no commentary outside JSON).
"""


def current_week_key(ref_date: dt.date | None = None) -> str:
    d = ref_date or dt.date.today()
    iso = d.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def week_slot_schedule_iso(week_key: str, day_slot: str) -> str:
    """Resolve an ISO week key + day_slot prefix to an internal planned `YYYY-MM-DDTHH:MM` timestamp."""
    m = re.match(r"^(\d{4})-W(\d{2})$", str(week_key or "").strip())
    if not m:
        return ""
    year, week = int(m.group(1)), int(m.group(2))
    low = str(day_slot or "").strip().lower()
    day_map = [
        ("monday", 1, "18:00"),
        ("tuesday", 2, "12:30"),
        ("wednesday", 3, "18:00"),
        ("thursday", 4, "12:30"),
        ("friday", 5, "18:00"),
        ("saturday", 6, "12:00"),
        ("sunday", 7, "12:00"),
    ]
    iso_day, hhmm = 1, "18:00"
    for prefix, d_num, default_time in day_map:
        if low.startswith(prefix) or prefix in low:
            iso_day, hhmm = d_num, default_time
            break
    try:
        d_obj = dt.date.fromisocalendar(year, week, iso_day)
        return f"{d_obj.isoformat()}T{hhmm}"
    except ValueError:
        return ""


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
    # Dynamically pick 3-4 diverse reference examples (excluding retired UNLXCK IQ posts)
    refs = []
    scored = []
    for p in all_posts:
        pil_low = str(p.get("pillar") or "").lower()
        fmt_low = str(p.get("format") or "").lower()
        if "unlxck iq" in pil_low or "fight_iq" in fmt_low or "unlxck iq" in str(p.get("hook") or "").lower():
            continue
        score = 0
        if p.get("status") in ("approved", "published"):
            score += 3
        if focus_pillar and focus_pillar.lower() in pil_low:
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
                "slide_kinds": [s.get("kind") for s in (p.get("slides") or []) if s.get("kind") != "fight-iq-lab"],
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
        if m["filename"] not in RETIRED_AI_FILES
    ]

    return {
        "strategy_docs": strategy_summary,
        "reference_examples": refs,
        "recent_history": history,
        "founder_feedback": store.list_recent_feedback(limit=10),
        "active_media": active_media,
    }


def _sanitize_generated_post(raw: dict[str, Any], active_filenames: set[str]) -> dict[str, Any]:
    """Enforce template safety, ban UNLXCK IQ & retired backgrounds, and forbid invented telemetry %."""
    post = dict(raw)
    if "unlxck iq" in str(post.get("pillar") or "").lower():
        post["pillar"] = "Athlete & Corner Debates"
    for text_key in ("hook", "caption", "topic", "angle"):
        if post.get(text_key):
            post[text_key] = re.sub(r"UNLXCK\s*/?\s*IQ", "FIGHT DEBATE", str(post[text_key]), flags=re.I)

    slides = post.get("slides") or []
    total_slides = len([s for s in slides if isinstance(s, dict)])
    clean_slides: list[dict[str, Any]] = []
    for s_idx, s in enumerate(slides):
        if not isinstance(s, dict):
            continue
        sc = dict(s)
        kind = str(sc.get("kind") or "hud-photo-minimal")
        # Convert any accidental fight-iq-lab card into an athlete A/B debate card
        if kind == "fight-iq-lab":
            opts = sc.get("options") or []
            opt_a = str((opts[0] if len(opts) > 0 and isinstance(opts[0], dict) else {}).get("text") or sc.get("optionA") or sc.get("option_a") or "PRESSURE EARLY")
            opt_b = str((opts[1] if len(opts) > 1 and isinstance(opts[1], dict) else {}).get("text") or sc.get("optionB") or sc.get("option_b") or "READ & COUNTER")
            sc = {
                "kind": "ab-poll-lab",
                "kicker": "GYM DEBATE",
                "headline": str(sc.get("question") or sc.get("headline") or post.get("hook") or "WHAT'S YOUR CALL?"),
                "labelA": "SIDE A",
                "optionA": opt_a,
                "labelB": "SIDE B",
                "optionB": opt_b,
                "footer": "FIGHTERS & COACHES — DROP A OR B",
            }
            kind = "ab-poll-lab"
        elif kind not in ALLOWED_SLIDE_KINDS:
            kind = "hud-photo-minimal"
        sc["kind"] = kind

        # Normalize snake_case / alternate field names returned by LLMs to exact template keys
        if not sc.get("sub") and sc.get("body") and kind != "story-short-reminder":
            sc["sub"] = str(sc.get("body")).strip()
        if kind == "story-short-reminder" and not sc.get("body") and sc.get("sub"):
            sc["body"] = str(sc.get("sub")).strip()

        if kind == "hud-photo-minimal":
            if not sc.get("kicker"):
                pil = str(post.get("pillar") or "UNLXCK").upper()
                sc["kicker"] = f"{pil} // 0{s_idx + 1}/0{total_slides}" if total_slides > 1 else pil
            if not sc.get("metricLeft"):
                sc["metricLeft"] = str(sc.get("metric_left") or post.get("topic") or "UNLXCK").upper()[:26]
            if not sc.get("metricRight"):
                sc["metricRight"] = str(
                    sc.get("metric_right") or ("SWIPE →" if total_slides > 1 and s_idx < total_slides - 1 else "STANDARD")
                ).upper()[:22]

        if kind == "ab-poll-lab":
            if not sc.get("optionA") and sc.get("option_a"):
                sc["optionA"] = str(sc.pop("option_a")).strip()
            if not sc.get("optionB") and sc.get("option_b"):
                sc["optionB"] = str(sc.pop("option_b")).strip()
            if not sc.get("labelA") and sc.get("label_a"):
                sc["labelA"] = str(sc.pop("label_a")).strip()
            if not sc.get("labelB") and sc.get("label_b"):
                sc["labelB"] = str(sc.pop("label_b")).strip()
            sc.setdefault("kicker", "ATHLETE DEBATE")
            sc.setdefault("labelA", "SIDE A")
            sc.setdefault("labelB", "SIDE B")
            sc.setdefault("footer", "DROP A OR B IN THE COMMENTS")

        if kind in ("hud-photo-minimal", "story-short-reminder", "ui-natural"):
            img = str(sc.get("img") or "").strip()
            if (
                not img
                or img.lower() == "auto"
                or img in RETIRED_AI_FILES
                or (active_filenames and img not in active_filenames)
            ):
                if kind == "ui-natural":
                    sc["img"] = "coach-tour/alerts.webp"
                else:
                    sc["img"] = "obsidian"

        if kind == "tactical-diagram":
            raw_bars = list(sc.get("bars") or [])
            if not raw_bars and isinstance(sc.get("nodes"), list):
                palette = ["#8A909E", "#E0354F", "#F5F6F8"]
                pcts = [42, 88, 65]
                for ni, node in enumerate(sc["nodes"][:3]):
                    if isinstance(node, dict):
                        raw_bars.append(
                            {
                                "label": str(node.get("label") or f"POINT 0{ni + 1}").upper()[:28],
                                "pct": pcts[ni % len(pcts)],
                                "valueLabel": str(node.get("text") or "FOCUS").upper()[:28],
                                "color": palette[ni % len(palette)],
                            }
                        )
            bars = []
            for b in raw_bars:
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
                "kicker": "ATHLETE DEBATE",
                "headline": str(post.get("hook") or "WHAT'S YOUR CALL?"),
                "optionA": "OPTION A",
                "optionB": "OPTION B",
                "footer": "DROP A OR B IN THE COMMENTS",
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
    data_dir: Any | None = None,
    llm_caller: Any | None = None,
) -> dict[str, Any]:
    """Generate a weekly content slate (Mon–Sat; Sunday Rest) with auto-staged authentic photography."""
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
            "slot": "Monday · Athlete & Corner Debate",
            "post_type_hint": "carousel (2 slides: hud-photo-minimal Slide 1 thumbnail + ab-poll-lab Slide 2)",
            "notes": (
                "Engage GENERAL ATHLETES & fighters first (controversial gym/sparring question, fight-week dilemma, "
                "or fighter-vs-coach perspective). NEVER mention UNLXCK IQ. Include companion Story interactive poll "
                "in poll_question + poll_options."
            ),
        },
        {
            "slot": "Wednesday · Gym Culture / Psychology / Camp Craft",
            "post_type_hint": "carousel (3-4 slides)",
            "notes": (
                "Open with a scroll-stopping hud-photo-minimal Slide 1 (with specific visual_search_query). "
                "Rotate across Gym Culture, Sports Psychology, Storytelling, Camp Architecture, or Combat Science — "
                "do NOT make every week a dry coaching lecture."
            ),
        },
        {
            "slot": "Friday · Product Showcase / Real Gym Problem",
            "post_type_hint": "carousel or reel",
            "notes": (
                "Connect a recognisable gym/camp problem (hud-photo-minimal Slide 1) to a real UNLXCK UI screen "
                "(ui-natural Slide 2) OR tell an authentic team/coaching story. Keep Friday app-progress Story natural "
                "(put a 1-line raw BTS Story note in poll_question)."
            ),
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
                    "notes": (
                        "Use kind='story-short-reminder' with img='auto' and a specific visual_search_query "
                        "(e.g. 'boxer wrapping hands dark gym locker room black and white photography') + a sharp original "
                        "combat-sport metaphor or mindset reflection (zero generic motivational clichés)."
                    ),
                },
                {
                    "slot": "Saturday · Story (Fighter / Coach Feature)",
                    "post_type_hint": "story",
                    "notes": "Use kind='story-one-to-watch' with headline='COACH SPOTLIGHT' (or 'ONE TO WATCH') for weekend feature. Sunday is Rest.",
                },
            ]
        )

    slide_schemas = {
        "hud-photo-minimal": {
            "kind": "hud-photo-minimal",
            "img": "auto",
            "kicker": "SHORT KICKER (e.g. GYM CULTURE // 01/03)",
            "headline": "SCROLL-STOPPING HOOK (<= 6 WORDS)",
            "metricLeft": "SHORT CONTEXT TAG",
            "metricRight": "SWIPE →",
        },
        "ab-poll-lab": {
            "kind": "ab-poll-lab",
            "kicker": "ATHLETE DEBATE",
            "headline": "POLARISING QUESTION?",
            "labelA": "OPTION A LABEL (e.g. CALL IT NOW)",
            "optionA": "CONCRETE CHOICE A",
            "labelB": "OPTION B LABEL (e.g. WAIT FOR THE BELL)",
            "optionB": "CONCRETE CHOICE B",
            "footer": "DROP A OR B IN THE COMMENTS",
        },
        "tactical-diagram": {
            "kind": "tactical-diagram",
            "kicker": "CAMP REALITY",
            "headline": "PUNCHY INSIGHT HEADLINE",
            "sub": "1-2 crisp sentences explaining why.",
            "bars": [
                {"label": "METRIC NAME", "pct": 85, "valueLabel": "QUALITATIVE LABEL (NO %)", "color": "#E0354F"},
                {"label": "CONTRAST METRIC", "pct": 35, "valueLabel": "QUALITATIVE LABEL (NO %)", "color": "#8A909E"},
            ],
        },
        "phase-curve": {
            "kind": "phase-curve",
            "kicker": "CAMP ARCHITECTURE",
            "headline": "GPP → SPP → TAPER",
            "sub": "1-2 crisp sentences.",
        },
        "ui-natural": {
            "kind": "ui-natural",
            "backdrop": "whitegraffiti",
            "img": "verified coach-tour/* or tour/* filename from active_media",
            "kicker": "UNLXCK WORKSPACE",
            "headline": "SHORT VALUE HEADLINE",
            "sub": "1 crisp sentence connecting the screen to the problem.",
        },
        "story-one-to-watch": {"kind": "story-one-to-watch", "headline": "ONE TO WATCH or COACH SPOTLIGHT"},
        "story-short-reminder": {
            "kind": "story-short-reminder",
            "img": "auto",
            "kicker": "SHORT REMINDER",
            "headline": "OPENING METAPHOR OR REFLECTION.",
            "body": "Second short paragraph landing the combat-sports lesson cleanly.",
        },
    }

    user_prompt = json.dumps(
        {
            "task": (
                "Generate the complete CONTENT OS weekly schedule (Mon–Sat; Sunday Rest; Trial Reels separate) "
                "with scroll-stopping Slide 1 hooks, athlete-relatable community energy, and distinct visual_search_query "
                "descriptions for every photo-based post. NEVER use UNLXCK IQ or ringside.webp."
            ),
            "week_key": wk,
            "required_slots": required_slots,
            "slide_schemas": slide_schemas,
            "output_schema": {
                "posts": [
                    {
                        "day_slot": "string",
                        "pillar": "one of the 8 social pillars (NEVER UNLXCK IQ)",
                        "objective": "community_reach | authority_saves | debate_comments | coach_conversion",
                        "commercial_lens": "coach | hybrid | craft",
                        "post_type": "single | carousel | reel | story",
                        "format": "string",
                        "topic": "short topic phrase",
                        "angle": "specific angle",
                        "hook": "scroll-stopping post hook",
                        "caption": "Instagram caption",
                        "script": "complete Reel production sheet with Path A & Path B (No-Gym-Footage) if reel, else empty",
                        "poll_question": "companion Story poll or open-ended athlete question",
                        "poll_options": ["optional 2-3 short poll options"],
                        "visual_search_query": "6-10 word authentic dark editorial boxing/MMA/Muay Thai gym photography query matched to this post's exact subject & emotion (always include boxing, MMA, or Muay Thai)",
                        "media_request": "concise note on the photo subject/mood for founder review",
                        "research_sources": "verified citations used, or empty",
                        "slides": "array of slide objects strictly using exact camelCase keys from slide_schemas",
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

    active_filenames = {
        m["filename"]
        for m in store.list_media(include_retired=False)
        if m["filename"] not in RETIRED_AI_FILES
    }
    existing_posts = store.list_posts()
    created: list[dict[str, Any]] = []
    warnings: list[str] = []
    used_candidate_urls: set[str] = set()
    used_week_filenames: set[str] = set()

    def _discover_and_stage_media(post_obj: dict[str, Any], raw_post: dict[str, Any]) -> list[dict[str, Any]]:
        slides = post_obj.get("slides") or []
        photo_slides = [
            s for s in slides if str(s.get("kind") or "") in ("hud-photo-minimal", "story-short-reminder")
        ]
        if not photo_slides:
            return []
        slide_vsq = next(
            (str(s.get("visual_search_query") or "").strip() for s in photo_slides if s.get("visual_search_query")),
            "",
        )
        raw_q = str(
            raw_post.get("visual_search_query")
            or slide_vsq
            or post_obj.get("media_request")
            or f"{post_obj.get('topic') or post_obj.get('pillar') or 'boxing fighter'} dark gym photography"
        ).strip()
        q = re.sub(r"\([^)]*\)", "", raw_q)
        q = re.sub(r"^(phone upload|upload|import|swap)\s*:\s*", "", q, flags=re.I).strip()[:120]
        if not q:
            return []
        if not any(sport in q.lower() for sport in ("box", "mma", "muay", "fighter", "sparring")):
            q = f"boxing fighter {q}"[:130]
        try:
            from content.media_discovery import discover_external_images, import_external_image

            # Discover from Pinterest first for gritty editorial combat aesthetic, then open web/stock
            disc = discover_external_images(q, source="pinterest", limit=10)
            items = list(disc.get("results") or [])
            if len(items) < 4:
                disc2 = discover_external_images(q, source="all", limit=10)
                items.extend(disc2.get("results") or [])
        except Exception:
            return []

        distinct_Pool: list[dict[str, Any]] = []
        seen_local: set[str] = set()
        for it in items:
            u = str(it.get("image_url") or "")
            if not u or u in used_candidate_urls or u in seen_local:
                continue
            seen_local.add(u)
            distinct_Pool.append(it)
            if len(distinct_Pool) >= 6:
                break

        staged_asset: dict[str, Any] | None = None
        remaining_cands: list[dict[str, Any]] = []

        for cand in distinct_Pool:
            u = str(cand.get("image_url") or "")
            if staged_asset is None and data_dir is not None:
                try:
                    asset = import_external_image(
                        store,
                        data_dir,
                        u,
                        label=str(cand.get("title") or q)[:80],
                        category="photo_scene",
                        tags=f"auto_discovered,{post_obj.get('week_key','')}",
                        source_type=str(cand.get("source_type") or "web"),
                        source_url=str(cand.get("source_url") or u),
                        license_note=str(cand.get("license_note") or ""),
                        rights_status=str(cand.get("rights_status") or "review_required"),
                        timeout=10,
                    )
                    if asset.get("filename") and asset["filename"] not in used_week_filenames:
                        staged_asset = asset
                        used_week_filenames.add(asset["filename"])
                        used_candidate_urls.add(u)
                        cand_copy = dict(cand)
                        cand_copy["staged_filename"] = asset["filename"]
                        cand_copy["asset_id"] = asset["asset_id"]
                        remaining_cands.append(cand_copy)
                        continue
                except Exception:
                    continue
            if len(remaining_cands) < 4:
                used_candidate_urls.add(u)
                remaining_cands.append(cand)

        if staged_asset is not None:
            for ps in photo_slides:
                if ps.get("img") in (None, "", "obsidian", "auto", "ringside.webp"):
                    ps["img"] = staged_asset["filename"]
            src_label = staged_asset.get("source_type") or "web"
            post_obj["media_request"] = (
                f"Auto-staged authentic photo ({src_label} · rights: {staged_asset.get('rights_status', 'review_required')}). "
                f"Swap, crop, or verify rights before publishing."
            )
        return remaining_cands

    for idx, rp in enumerate(raw_posts, start=1):
        clean = _sanitize_generated_post(rp, active_filenames)
        # Never overwrite existing posts: generate unique ID per week + slot + random suffix
        day_tag = re.sub(r"[^A-Z]", "", str(clean.get("day_slot") or f"P{idx}").upper())[:3] or f"P{idx}"
        cid = f"GEN-{wk.replace('-', '')}-{day_tag}-{secrets.token_hex(2).upper()}"
        clean["content_id"] = cid
        clean["week_key"] = wk
        if not clean.get("scheduled_at"):
            clean["scheduled_at"] = week_slot_schedule_iso(wk, str(clean.get("day_slot") or ""))

        # Discover & auto-stage visually distinct external photography for image-based posts
        if llm_caller is None:
            cands = _discover_and_stage_media(clean, rp if isinstance(rp, dict) else {})
            if cands:
                clean["media_candidates"] = cands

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

    active_filenames = {
        m["filename"]
        for m in store.list_media(include_retired=False)
        if m["filename"] not in RETIRED_AI_FILES
    }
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
        prev_img = str((slides[idx] or {}).get("img") or "").strip()
        sanitized = _sanitize_generated_post({"slides": [new_slide]}, active_filenames)["slides"][0]
        if sanitized.get("img") == "obsidian" and prev_img and prev_img not in RETIRED_AI_FILES:
            sanitized["img"] = prev_img
        slides[idx] = sanitized
        patch["slides"] = slides
    elif target == "concept":
        prev_slides = list(post.get("slides") or [])
        prev_photo = next(
            (
                str(s.get("img") or "").strip()
                for s in prev_slides
                if str(s.get("img") or "").strip()
                and str(s.get("img") or "").strip() not in RETIRED_AI_FILES
                and str(s.get("kind") or "") in ("hud-photo-minimal", "story-short-reminder")
            ),
            "",
        )
        sanitized = _sanitize_generated_post(parsed, active_filenames)
        if prev_photo:
            for s in sanitized.get("slides") or []:
                if s.get("img") == "obsidian" and s.get("kind") in ("hud-photo-minimal", "story-short-reminder"):
                    s["img"] = prev_photo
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

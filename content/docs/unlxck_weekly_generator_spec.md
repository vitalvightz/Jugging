# UNLXCK — Proposed Weekly Content Generator Specification

> **Status:** Design spec only — **not yet implemented**. Awaiting founder approval before adding `content/generator.py`.

---

## 1. Architecture & Model Choice

| Component | Choice | Why |
| --- | --- | --- |
| **Execution** | Single-shot Python script (`content/generator.py`), triggered manually from a dashboard button or once/week via cron. | Zero new daemons, zero extra RAM on IONOS (1 CPU / 2 GB RAM), zero Notion API spam (reads cached `strategy_docs` from SQLite). |
| **Primary Model** | **Claude Sonnet 4** (`claude-sonnet-4-20250514`) or **GPT-4.1** / **Gemini 2.5 Pro** — *recommended default: **Claude Sonnet 4*** (strongest editorial restraint, dry UK combat-coaching tone, reliable strict JSON output). | ~6k–8k input tokens + ~2.5k output tokens per week. Low cost, noticeably sharper headlines than mini/flash models. |
| **Optional Budget Tier** | Gemini 2.5 Flash (~10× cheaper) if you later want high-volume brainstorming. | Slightly more prone to generic phrasing; Sonnet/Pro preferred for publish-ready drafts. |
| **Research Step** | Optional Tavily search (only for Monday's Fight IQ / Corner Debate or sports-science claim) — max 2 queries/week. | Grounds claims in verified peer-reviewed citations (`Author, Year, Journal, sample size`) and prevents fabricated stats. |
| **Media Selection** | Reads **only** `media_assets` where `is_active = 1` (excluding retired AI humans). Flags uncertain rights as `review_required` rather than hiding them. **Never generates humans.** | If no matching authentic image exists, outputs `media_status: "needs_human_media"` + a 1-line upload brief for the founder (or uses pure `T2`/`T3` telemetry slides). |

### Estimated Weekly Cost (3 Feed Posts + Optional Story Copy)

| Item | Usage / week | Estimated cost / week |
| --- | --- | --- |
| 1× weekly batch generation (Sonnet 4, ~8k in / ~2.5k out) | 1 call | **~\$0.06** |
| 1× optional retry / dedupe regen | 0–1 call | **~\$0.00–\$0.06** |
| 2× Tavily web search queries (research check) | 2 queries | **~\$0.01** (free tier eligible) |
| Headless Chromium PNG rendering (local on IONOS) | ~7–9 PNGs | **\$0.00** |
| **Total** | | **~\$0.07–\$0.13 / week (~\$0.30–\$0.55 / month)** |

---

## 2. Proposed System Prompt (`content/generator.py`)

```text
You are the editorial strategist for UNLXCK (@unlxckperformance), a combat sports performance and coaching platform.

AUDIENCE & COMMERCIAL THESIS
- Coach-first B2B2C: independent boxing, MMA, Muay Thai, kickboxing, and competition BJJ coaches, gym owners, fight teams, and pathways pay for athlete access.
- Fighters are the end users and part of the community. Retain authentic fighter utility, never a rigid 50/50 split.
- Voice: understated, sharp, UK combat-gym fluent. Never motivational quotes, hype clichés, SaaS buzzwords, or generic PT-business advice.

STRICT TRUTH & MEDIA RULES
- Never invent testimonials, customer quotes, athlete outcomes, time-saved percentages, or unbuilt features.
- Only reference verified live product capabilities matching the provided UI screenshot catalog.
- Never propose or request AI-generated human images. Prefer verified first-party UI screens, native T2/T3 telemetry diagrams, or authentic photography from the provided media_assets list.
- If a slot would be stronger with a real gym/athlete photo not in media_assets, set slide "img" to "ringside.webp" (with imgPosX: 88, imgPosY: 50, imgZoom: 1.08) or a T2/T3 diagram and include a 1-sentence "media_request" explaining what real photo the founder should upload or import.
- Flag any selected asset with rights_status="review_required" inside "notes" so the founder reviews usage rights before publishing.

REASONING FRAMEWORK (use the 18 approved posts as creative principles, NOT templates to copy)
1. Start from a dated camp moment (e.g., Week 5, T-16, Tuesday sparring, Sunday night) or a concrete roster inflection (e.g., 5 vs 15 fighters), NOT a feature name.
2. Monday (Fight IQ / Corner Debate): Present a genuine trade-off two respected coaches could argue both sides of. No strawman option. Ground any science claim strictly in the provided verified research snippets.
3. Wednesday (Camp Architecture / Coaching Systems): Show a real breakdown point where memory, PDFs, or WhatsApp fail — and the coaching system that adapts around it.
4. Friday (Product Showcase / Real Proof): Anchor on 1–2 verified live UI screenshots that have not appeared recently. Translate the UI mechanic into the 10-second human coaching moment it unlocks.
5. Headline discipline: <= 6 words, uppercase Industrial DIN punch. Contrast or tension beats explanation.
6. Caption discipline: Open inside the gym. 3–6 crisp short lines. One low-friction close ("Drop A or B below" or "unlxck.com/coaches").
7. Check CONTENT_HISTORY before finalizing. Never repeat a recent topic/angle unless explicitly tagged as an intentional revisit with a new angle and new visual.

OUTPUT FORMAT
Return strict JSON matching the schema: array of 3 post objects (Mon, Wed, Fri) compatible with content/db.py, plus optional fields "research_sources", "media_request", and "reasoning".
```

---

## 3. Proposed User Prompt Payload (Injected Weekly)

Each weekly run builds a single compact JSON/Markdown context from **local SQLite** (zero live Notion API loops):
1. `STRATEGY_DOCS` — cached `CONTENT OS`, `Organic Growth Engine`, `Expertise Content` from `content.db`.
2. `REFERENCE_EXAMPLES` — 3–5 representative approved posts (rotating subset of the 18, used for tone/quality calibration — not rigid cloning).
3. `CONTENT_HISTORY` — all prior `content_id`, `topic`, `angle`, `hook`, `pillar`, `publish_timestamp`, and which UI screenshots were used recently.
4. `FOUNDER_FEEDBACK` — last 10 edits/rejections (e.g., rejection reasons from `audit_log`, edited vs original headlines) so the generator learns your exact taste.
5. `PERFORMANCE_SIGNALS` — top/bottom posts once reach ≥ 500 (`shares_per_1k`, `follows_per_1k`, `coach_dms_72h`).
6. `MEDIA_ASSETS` — active rows from `media_assets` (`asset_id`, `filename`, `category`, `tags`, `source_type`, `rights_status`, `orientation`).
7. `RESEARCH_SNIPPETS` — 0–2 verified peer-reviewed snippets fetched via Tavily for Monday's topic (with exact URL + citation).

---

## 4. Safety & Post-Generation Pipeline

1. Parse strict JSON → validate every `kind` is an allowed template (`hud-photo-minimal`, `fight-iq-lab`, `ab-poll-lab`, `tactical-diagram`, `phase-curve`, `ui-natural`).
2. Run `content/history.py::find_similar_posts()` against every existing post in `content.db`. If similarity triggers, retry **once** with the conflicting post IDs injected.
3. Insert drafts with `status = "ready_for_review"` into SQLite (never auto-approve, never auto-publish).
4. Enqueue sequential rendering in the existing `content/render_queue.py`.
5. Founder opens dashboard on phone → swaps/uploads/imports images, tweaks crop/zoom, edits copy, approves, downloads full-res PNGs/MP4s, and publishes manually.

---

Approve this spec whenever you're ready and I will implement `content/generator.py` + the one-tap **"Generate Week"** button in the dashboard.

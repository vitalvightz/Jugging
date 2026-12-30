# UNLXCK — Weekly Content Generator Specification (v2.1)

> **Status:** Active production specification (`gpt-6.2-sol` default). Updated December 2026 for athlete-first community debates, exclusion of in-app-exclusive `UNLXCK IQ`, and distinct subject-matched authentic photography.

---

## 1. Commercial & Brand Direction

- **Primary commercial ICP:** Independent combat coaches, gym owners, fight teams, and competitive pathways (boxing, MMA, Muay Thai, kickboxing, competition BJJ) — B2B2C-led.
- **Social audience & community balance:** While coaches are our commercial customer, our social audience includes athletes and the wider combat sports community. **Polls and debates primarily engage general athletes.** Mix relatable gym experiences, controversial sporting questions, humour, psychology, storytelling, and community culture with targeted coach education and product proof where appropriate.
- **In-app exclusivity:** **`UNLXCK IQ` is an exclusive in-app feature** and is strictly excluded from social media content generation.
- **Anti-patterns:** Do not force every post to address coaches or promote software. Avoid predictable weekly formulas, generic motivational quotes, repetitive coaching scenarios, and **never** invent statistics, testimonials, telemetry percentages, scientific findings, or unbuilt product capabilities.

---

## 2. Creative Intelligence & Flexible Rotation

The original **18 approved posts** (`content/bank/approved_18_posts.json`) and the creative reference angles stored in Notion **`CONTENT OS`** act as **creative calibration references**, not rigid fill-in-the-blank templates.

### Eight Social Editorial Pillars (Flexible Rotation)

| Pillar | Primary Objective | Typical Visual / Format | Product Mention? |
| --- | --- | --- | --- |
| **Athlete & Corner Debates** | Athlete/community comments, polls, debate | `T2` A/B card or `T1` | None |
| **Gym Culture** | Shares, tags, humour, community warmth | `T1` / `T2` / Reel | None |
| **Sports Psychology** | Saves, shares, athlete & coach resonance | `T1` / Reel / Story | None |
| **Storytelling** | Depth, trust, lived combat experiences | `T1` / Carousel / Reel | None or subtle |
| **Camp Architecture** | Saves, shares, training structure & craft | `T1 + T3 + T4` carousel | Natural when relevant |
| **Coaching Capacity** | Qualified coach visits & DMs | `T1 + T3 + T4` carousel | Natural |
| **Combat Science** | Evidence-based authority, shares, saves | `T1` / `T3` / Reel | Optional / none |
| **Product Showcases** | Coach demos, pilots, product clarity | `T4` carousel or UI Reel | Direct (problem-first) |

**Rotation rule:** Each weekly slate (Mon–Sat) mixes community/athlete engagement (athlete debates, gym culture, humour, psychology, storytelling with zero software pitch) alongside focused coaching/product value so the feed feels alive and culturally authentic.

### Instagram Stories (Retained & Expanded)

Stories keep UNLXCK's original voice and community energy alive without turning the main feed back into a quote page:
1. **`SHORT REMINDER` (`story-short-reminder`):** Short, meaningful metaphors/analogies and sport-specific mindset reflections (not clichés).
2. **Open-ended questions:** Single crisp prompt encouraging written DM/sticker replies from athletes and coaches.
3. **Interactive athlete polls & debates:** Companion polls for Monday/Wednesday topics (kept strictly separate from captions in `poll.txt`).
4. **Spotlights & natural BTS:** `ONE TO WATCH` / `COACH SPOTLIGHT` (`story-one-to-watch`) and raw, un-templated Friday app-progress / gym clips.

---

## 3. Visual Intelligence, Authentic Media & Manual Control

- **`ringside.webp` retired from automatic selection:** Generic repeated ring backgrounds make the grid look repetitive and stock-like. `ringside.webp` is retired from automatic selection (`is_active = 0`).
- **Subject-matched automatic discovery & staging:** For every photo-based post (`T1`, `story-short-reminder`), the generator crafts a subject-specific visual query matched to the emotion, setting, and composition of the post, discovers distinct authentic photography across **Pinterest, open web, Pexels, Unsplash, and Wikimedia Commons**, automatically imports a distinct top candidate into the local Media Library (`rights_status = "review_required"`), and attaches alternate candidates so **no two posts in a week repeat a background**.
- **First-slide attention rule:** Slide 1 must stop the scroll through strong figure-ground composition, emotional or cultural recognition, and ≤6 punchy Industrial DIN words creating immediate curiosity or tension.
- **Provenance & rights tracking:** Every discovered or imported asset records `source_type`, `source_url`, `license_note`, and `rights_status` (`verified`, `review_required`, `restricted`, `retired`).
- **Hard ban on AI humans:** Never generate images containing humans or human limbs. Non-human textures, diagrams, and native `T2`/`T3` telemetry graphics are allowed.
- **Full phone-first override:** On any image-based slide, the founder can swap from the reusable **Media Library**, 1-tap swap from suggested external candidates, upload directly from phone, import via URL, and adjust **Crop X / Crop Y / Zoom** + regenerate immediately — preserving all typography, overlays, layout, and written copy.

---

## 4. Complete Reel Production Packages (With No-Gym-Footage Fallback)

Whenever the generator produces a Reel (`post_type = "reel"`), it outputs a complete production sheet stored in `script` / package sidecars:
1. **Opening hook** (0–3s visual + text hook).
2. **Full script & beat-by-beat scene sequence** (timestamped).
3. **On-screen text** (exact short lines sized for safe zones).
4. **Footage plan — Dual Path:**
   - **Path A (If gym footage is available):** Exact shot suggestions (e.g., 2s ring apron, 3s wrap close-up, 3s bag round).
   - **Path B (No-Gym-Footage Alternative — mandatory on every Reel):** Ready-to-edit sequence built purely from live UNLXCK screen recordings/screenshots (`T4`), kinetic Industrial DIN typography cards, native `T2`/`T3` diagrams, and available reviewed/first-party photography.
5. **Editing instructions:** Cut pacing, hold durations, audio/music mood, SFX cues, and caption placement.
6. **Caption & `1080×1920` cover** (rendered via existing `build_reel_cover_html` with 4:5 grid-safe center framing).

---

## 5. Notion Source of Truth, Dynamic Retrieval & Adaptive Research

### Notion Sync Coverage Audit
`content/notion_sync.py` currently syncs 4 strategic pages via the shared rate-limit manager (`outreach/notion.py` → `tools/sync_notion_followups.py`):
- `content_os` — `CONTENT OS` (`248d6e71-8d27-81ff-bebf-d8ff3480cb8d`) *(updated with the 9 pillars & creative references)*
- `organic_growth` — `Organic Growth Engine` (`42ad6e71-8d27-8105-a223-c6c18f0ff5b7`)
- `icp_research` — `ICP & Brand Strategy` (`248d6e71-8d27-80a2-b6c0-fb6a4bc25db4`)
- `commercial_strategy` — `Commercial Strategy (MONETIZATION)` (`2e5d6e71-8d27-80db-8f3f-cc012da83d18`)

**Required 1-entry addition during implementation:**
- `expertise_content` — `Expertise Content` (`3c7d6e71-8d27-80ac-ac34-fa32a7dde992`)

All reads during generation come from local SQLite (`strategy_docs`), preserving the shared Notion rate limiter and adding zero extra Notion API calls per draft.

### Dynamic Retrieval (No Oversized Static Prompt)
Instead of stuffing all 18 posts, all Notion docs, and full history into one bloated prompt, `content/generator.py` builds a **compact, slot-targeted context** for each generation call:
1. **Core brand & voice rules** (short ~350-token system prompt + key rules extracted from `CONTENT OS`).
2. **2–3 dynamically retrieved reference posts** matching the target pillar/objective (from `approved_18_posts.json` + highest-performing approved posts in `content.db`).
3. **Recent history window** (last 20 post `topic` / `angle` / `hook` / `pillar` + recently used UI screenshots) to prevent repetition.
4. **Targeted founder feedback** (last 8–10 rejection notes and notable headline/caption edits from `audit_log`).
5. **Objective-matched performance signals** (once posts reach ≥500 reach).
6. **Relevant active `media_assets`** filtered by category/tags (never retired AI humans).

### Adaptive Research Depth
No arbitrary 2-search cap — research depth scales with claim complexity:
- **Level 0 (0 searches):** Gym Culture, Storytelling, Product Showcase (verified solely against local UI catalog + live product capabilities).
- **Level 1 (1–2 searches):** Corner Debate or Camp Architecture touching a general coaching principle.
- **Level 2 (3–5 searches):** Combat Science or Sports Psychology posts making empirical claims — requires verified peer-reviewed citation (`Author, Year, Journal, finding`) before drafting. If no credible source is found, drop the claim rather than inventing or exaggerating it.

---

## 6. Learning Loop, Objective-Matched Evaluation & Granular Control

### Objective-Matched Evaluation
Content is tagged with an `objective` (`community_reach`, `authority_saves`, `debate_comments`, `coach_conversion`) so the learning loop never penalizes a Gym Culture or Sports Psychology post for having zero immediate demo bookings:
- `community_reach` / `debate_comments`: weighted on **shares per 1k**, **comments**, **follows per 1k**, and **reach**.
- `authority_saves`: weighted on **saves**, **shares per 1k**, and **watch time**.
- `coach_conversion`: weighted on **qualified coach profile visits**, **coach DMs**, and **booked demos/pilots** alongside saves/shares.

### Granular Regeneration (Phone-First Control)
Avoid forcing a full weekly rebuild when only one piece misses the mark. Support targeted regeneration endpoints reusing `content/server.py` + `content/render_queue.py`:
- `POST /api/generate/week` — generate a full weekly slate (Mon/Wed/Fri + optional Story prompts) into `ready_for_review`.
- `POST /api/posts/<id>/regenerate-part` with `{ "target": "concept" | "slide" | "caption" | "script" | "media_brief", "slide_idx": 0, "instruction": "..." }` — regenerates **only** the requested part while preserving everything else the founder already likes.

---

## 7. Model Selection & Cost Verification Protocol

Rather than picking a default model blindly:
1. **Pre-implementation bake-off:** Run the exact same dynamic prompt + SQLite context across **3 candidate models** (e.g., **Claude Sonnet 4**, **GPT-4.1**, and **Gemini 2.5 Pro**) on 3 representative UNLXCK posts (1 Gym Culture, 1 Sports Psychology Reel, 1 Coaching Systems/Product post).
2. **Founder blind review:** Score each output on (a) authentic UK combat-gym voice, (b) originality & zero clichés, (c) strict factual restraint, and (d) valid template JSON on first pass.
3. **Actual cost tracking:** Log exact `model`, `input_tokens`, `output_tokens`, `search_queries`, and `estimated_usd` for every call in a lightweight `generation_log` table inside existing `content.db` — so weekly spend is measured from real API usage, not guessed.
4. **Expected ballpark (to be verified in bake-off):** ~\$0.05–\$0.18/week for 3 feed posts + Story prompts + 1–2 granular regenerations, with zero extra servers, databases, or pip bloat (pure Python stdlib `urllib.request` HTTP calls to the chosen provider API).

---

## 8. Three New Example Posts (Varied Creative Approaches)

*None of these recycle the 18 approved posts or the 3 earlier POC posts. Zero AI humans.*

---

### Example 1 — Gym Culture & Coach–Fighter Humour (Zero Software Pitch)
- **Pillar / Objective:** `Gym Culture` · `community_reach` (shares, tags, Story reposts)
- **Format:** 4-slide Carousel (`T1` cover + 3× `T2`/`T3` clean dark-lab cards)
- **Hook:** `Things Fighters Say vs What Coaches Hear`
- **Why it works:** Pure gym truth. Fighters tag their coach; coaches repost it to their Story with a laugh. Builds warm brand affinity with zero sales friction.
- **Media plan:** Real dark gym corner photo (uploaded/imported by founder, or `ringside.webp` cropped right at `X=88%` until replaced) for Slide 1; Slides 2–4 use native Obsidian dark-lab typography (`ab-poll-lab` / `tactical-diagram` style) — zero stock photos needed.
- **Slides:**
  - **Slide 1 (`T1`):** Kicker `GYM CULTURE // 01/04` · Headline `THINGS FIGHTERS SAY VS WHAT COACHES HEAR.` · Footer `COACH–FIGHTER TRANSLATOR` | `SWIPE 01/04 →`
  - **Slide 2 (`T2` A/B Contrast):** Kicker `TRANSLATION // 02/04` · Headline `"I'LL JUST GO LIGHT TODAY."` · Option A (`FIGHTER SAYS`): `TECHNICAL ROUNDS, 50% EFFORT` · Option B (`COACH HEARS`): `FULL WAR BY ROUND TWO`
  - **Slide 3 (`T2` A/B Contrast):** Kicker `TRANSLATION // 03/04` · Headline `"MY WEIGHT'S SOUND, COACH."` · Option A (`FIGHTER SAYS`): `ON TRACK FOR FRIDAY WEIGH-IN` · Option B (`COACH HEARS`): `HASN'T STEPPED ON SCALES SINCE TUESDAY`
  - **Slide 4 (`T2` A/B Contrast):** Kicker `TRANSLATION // 04/04` · Headline `"JUST A BIT TIGHT, NOTHING MAJOR."` · Option A (`FIGHTER SAYS`): `FINE TO SPAR SIX ROUNDS` · Option B (`COACH HEARS`): `PULL HIM OFF CONTACT BEFORE HE MAKES IT WORSE` · Footer `COACHES — WHAT'S THE ONE YOU HEAR EVERY WEEK?`
- **Caption:**
  > Every gym has the same three sentences on repeat.
  >
  > "I’ll just go light." (Round 2 looks like a title eliminator.)
  > "Weight’s sound." (Hasn’t seen a scale since Tuesday.)
  > "Just a bit tight." (Limping slightly to the water bottle.)
  >
  > Coaches — what’s the line your fighters say that you never believe? Drop it below.
- **Companion Story (Open-ended question):** *"What’s one thing fighters say in camp that coaches immediately see through?"* (Question sticker — prompts written replies.)

---

### Example 2 — Sports Psychology & Storytelling (Complete Reel Package + No-Gym-Footage Alternative)
- **Pillar / Objective:** `Sports Psychology` / `Storytelling` · `authority_saves` & `community_reach` (zero software pitch)
- **Format:** 22-second Reel (`post_type = "reel"`) + `1080×1920` Cover
- **Hook:** `Your Coach Sees 90 Minutes. What About the Other 22.5 Hours?`
- **Why it works:** Hits the real psychological gap in fight camps — boredom, late-night scrolling, skipping recovery, quiet discipline when nobody is filming. Deeply relatable to competitive fighters and reinforces what coaches wish their fighters understood.
- **Reel Production Sheet:**
  - **0–3s (Hook):**
    - *On-screen text:* `YOUR COACH SEES 90 MINUTES.`
    - *Voiceover / Text beat:* "Your coach sees ninety minutes in the gym."
    - *Path A (Gym footage):* Tight slow-mo clip of fighter walking out of a dim gym door, bag over shoulder.
    - *Path B (No-gym-footage alternative):* Dark `ringside.webp` slow 4% Ken Burns zoom-in with bold Industrial DIN text fade-in + subtle heartbeat/clock tick SFX.
  - **3–9s (Contrast):**
    - *On-screen text:* `THE OTHER 22.5 HOURS DECIDE THE CAMP.`
    - *Voiceover:* "They don’t see the 11pm scroll. The skipped meal. The four hours of sleep before morning roadwork."
    - *Path A:* Quick 1.5s cuts — phone screen glow in dark room, alarm clock `05:45`, water bottle on nightstand.
    - *Path B (No-gym-footage):* Native `T3` segmented bar graphic animating `GYM TIME: 6%` (crimson) vs `OUTSIDE THE GYM: 94%` (white/amber) on Obsidian grid, then 3 crisp 1.5s dark typography cards (`11:40 PM SCROLL` → `SKIPPED FUEL` → `5H SLEEP`).
  - **9–16s (The Turn):**
    - *On-screen text:* `MOST CAMPS AREN'T LOST IN SPARRING.`
    - *Voiceover:* "Most fighters don’t lose camps in hard sparring. They leak them quietly in the boring hours nobody posts."
    - *Path A:* Empty ring ropes or quiet bench shot, steady camera.
    - *Path B (No-gym-footage):* High-contrast B&W reviewed/first-party combat photo (or `ringside.webp` right-cropped) with dark vignette + crisp white DIN subtitle centered in safe zone.
  - **16–22s (Close):**
    - *On-screen text:* `PROTECT THE BORING HOURS.` / `@UNLXCKPERFORMANCE`
    - *Voiceover:* "Win the boring hours. The 90 minutes take care of themselves."
    - *Editing instructions:* Minimalist low-tempo dark ambient beat (no hype trap drops). Hard cuts on beat every 1.5–2s. Keep text inside center 4:5 safe box so it works on both Reels feed and grid cover.
- **Cover (`1080×1920` via `T1`):** Kicker `UNLXCK // CAMP REALITY` · Headline `90 MINUTES VS 22.5 HOURS.` · Metric `THE BORING HOURS` | `REEL · 0:22`
- **Caption:**
  > Everyone wants to train hard when the timer’s running and people are watching.
  >
  > The real separator in an 8-week camp is quieter: sleep when you’re wired, food when you’re tired, and honesty about recovery when nobody’s standing ringside.
  >
  > Your coach gets 90 minutes. You own the other 22.5 hours.

---

### Example 3 — Coaching Capacity & Natural Product Proof (Carousel + Story Poll)
- **Pillar / Objective:** `Coaching Capacity` + `Product Showcases` · `coach_conversion` (qualified coach visits, saves, DMs)
- **Format:** 4-slide Carousel (`T1` + `T3` + `T4` + `T4`)
- **Hook:** `Same Coach. Same Session. Two Completely Different Fighters.`
- **Why it works:** Opens with a human coaching truth (not a software feature), respects the coach's craft, and only introduces UNLXCK on Slides 3–4 as the quiet system that keeps individual context intact across a growing roster.
- **Slides:**
  - **Slide 1 (`T1`):** Kicker `COACHING CRAFT // 01/04` · Headline `SAME SESSION. TWO DIFFERENT FIGHTERS.` · Metric `INDIVIDUAL RESPONSE` | `SWIPE 01/04 →` *(Media: consented/reviewed corner photo or `ringside.webp` cropped right; flagged if founder wants to swap in a real gym shot)*
  - **Slide 2 (`T3` Telemetry Diagram):** Kicker `AFTER THE EXACT SAME 6 ROUNDS // 02/04` · Headline `ONE PLAN. TWO REALITIES.` · Sub `Fighter A leaves sharp and under-stimulated. Fighter B leaves cooked at RPE 9 with a sore shoulder.` · Bars: `FIGHTER A · PERCEIVED LOAD (RPE 6)` (60%, white) | `FIGHTER B · PERCEIVED LOAD (RPE 9)` (92%, crimson) | `WHATSAPP GROUP CHECK-IN SIGNAL` (25%, steel)
  - **Slide 3 (`T4` Real UI — `coach-tour/workload.webp`):** Kicker `READ THE RESPONSE // 03/04` · Headline `SEE HOW EACH FIGHTER ABSORBED IT.` · Sub `Weekly sessions, average RPE & sparring load per athlete — no guessing.`
  - **Slide 4 (`T4` Real UI — `coach-tour/feedback.webp`):** Kicker `ADJUST IN CONTEXT // 04/04` · Headline `TAILOR THE NEXT SESSION, NOT THE WHOLE GYM.` · Sub `Pin a note directly to Fighter B’s Thursday session. unlxck.com/coaches`
- **Caption:**
  > You can run the exact same six rounds for two fighters in the same weight class — and one walks out sharp while the other walks out flat.
  >
  > Good coaching isn’t writing ten separate programmes from scratch. It’s reading how each fighter actually absorbed the work and making the right small tweak before the next session.
  >
  > Swipe through how UNLXCK keeps individual load and coach notes attached to each fighter’s timeline →
  >
  > (Sample coach view shown. unlxck.com/coaches)
- **Companion Story (Interactive Poll):** *"Two fighters do the exact same sparring block — how do you spot who’s redlining first?"* Options: `Eye test in gym 👀` | `RPE / load logs 📊` | `1-to-1 chat 💬`

---

## 9. Next Step (Pending Approval)

Once you approve this revised spec:
1. Add `expertise_content` to `content/notion_sync.py::DEFAULT_STRATEGY_PAGES` (1-entry change, reusing the shared Notion rate limiter).
2. Run the 3-model blind bake-off on representative UNLXCK posts and report actual quality + API token cost.
3. Implement `content/generator.py`, `generation_log` in `content/db.py`, and the **Generate Week** + **Regenerate Part** controls in `content/server.py` and `content/ui.html`.

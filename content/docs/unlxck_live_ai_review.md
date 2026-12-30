# UNLXCK — Live AI Verification, Model Comparison & Populated Weekly Run

> **All API calls executed live against OpenAI and Tavily.** Zero credentials printed or committed. Nothing was published automatically. Default model locked to **`gpt-6.2-sol`**.

---

## 1. Live OpenAI Model Availability & Tavily Integration

- **`GET /v1/models` verified 95 active OpenAI models** on the account, including `gpt-6.3-astra`, `gpt-6.2-sol`, `gpt-6.1-terra`, `gpt-6-luna`, `gpt-5.4-mini`, `gpt-4.1`, `gpt-4.1-mini`, `gpt-4o`, and `gpt-4o-mini`.
- **Tavily REST fix (`Authorization: Bearer`):** Live testing caught a `401 Unauthorized` when sending `api_key` in the JSON body. Both `content/media_discovery.py` and `content/generator.py` now send `Authorization: Bearer <TAVILY_API_KEY>`, verified live with zero errors.
- **Discovery quality filters:** Watermarked/low-res thumbnail hosts (`istockphoto`, `shutterstock`, `gettyimages`, `alamy`, `dreamstime`, `123rf`, `ftcdn`, `lookaside.instagram`) are filtered out automatically. Uncertain rights remain flagged **`review_required`** for founder sign-off rather than excluded.

---

## 2. Live 3-Model Comparison (Identical 3-Post Brief)

| Model | Tokens (`in / out`) | Measured Cost (3 posts) | Creative Quality Assessment |
| --- | --- | --- | --- |
| **`gpt-6.2-sol`** *(Default)* | `1,678 / 2,252` | **\$0.0259** | **Clear winner.** Dry, understated, authentic UK combat-gym rhythm. Zero motivational clichés. |
| `gpt-6.1-terra` | `1,678 / 1,686` | \$0.0101 | Solid and safe, slightly flatter/plainer hooks. |
| `gpt-6-luna` | `1,678 / 2,194` | \$0.0013 | Noticeably generic; drifts toward coaching platitudes. |

Sample hooks & lines:
- **`gpt-6.2-sol`:** *"First night in a new gym, you don’t know where your shoes go, which bell means what or whether you’re meant to find a partner. Someone usually clocks it before you have to ask. Who did that for you?"*
- **`gpt-6.2-sol` (Reel hook):** *"Ever nodded in the corner and heard none of it?"* (`ONE CUE OR THREE?`)
- **`gpt-6.2-sol` (Granular caption regen — \$0.0047):** *"Tuesday’s session gets bumped. Thursday’s free on paper. If you move it, what does Friday’s session lose?"*

---

## 3. Live Full Mon–Sat Run Against Real Notion Strategy, History & Founder Feedback

Instead of a fresh empty database, this verification populated SQLite with:
- **5 real Notion strategy pages** (`CONTENT OS` updated with the 9 pillars & creative references, `Organic Growth Engine`, `Expertise Content`, `ICP & Brand Strategy`, `Commercial Strategy`).
- **24 real posts in `content_history`** (`approved_18_posts.json` + `story_templates.json` + `poc_posts.json`).
- **Founder feedback** (approvals on `UNLXCK-001` & `POC-MON-01`, published `UNLXCK-006`, rejected `UNLXCK-016` with note *"Too abstract/brand-slogan heavy; prefer concrete gym moments."*).
- **Connected external image discovery** (`discover_external_images()` called automatically inside `generate_week()`).

**Measured run metrics (`2027-W02`):**
- **Provider / Model:** `openai` / **`gpt-6.2-sol`** (default)
- **Tokens / Search:** `in=6,748`, `out=2,178`, `Tavily searches=1`
- **Measured cost:** **\$0.0353** for the entire 6-day week (Mon–Sat; Sunday Rest; Trial Reels separate)
- **Distinct external photo candidates suggested:** **6 unique URLs, 0 duplicates** across the week (`media_candidates` stored per post for 1-tap **Import & Use** in the dashboard Edit tab)

| Day | Content ID | Format | Pillar | Hook | External Candidates |
| --- | --- | --- | --- | --- | --- |
| **Mon** | `GEN-2027W02-MON-52B9` | Single (`ab-poll-lab`) | Corner Debate | `WOULD YOU STOP THE ROUND?` | 0 (native dark-lab graphic) |
| **Tue** | `GEN-2027W02-TUE-120F` | Story (`story-one-to-watch`) | Storytelling | `ONE TO WATCH` | 0 (background-only template) |
| **Wed** | `GEN-2027W02-WED-9D41` | Carousel (`T1 + 2×T3 + T4`) | Camp Architecture | `THE RING BOOKING’S OFF` | **3 distinct** (`review_required`) |
| **Thu** | `GEN-2027W02-THU-894D` | Story (`story-short-reminder`) | Sports Psychology | `SHORT REMINDER` | **3 distinct** (`review_required`) |
| **Fri** | `GEN-2027W02-FRI-7CAE` | Carousel (`2× T4 UI`) | Product Showcases | `WHICH SESSION WAS THAT?` | 0 (real UNLXCK UI screens) |
| **Sat** | `GEN-2027W02-SAT-4665` | Story (`story-one-to-watch`) | Gym Culture | `COACH SPOTLIGHT` | 0 (background-only template) |

**Highlight sample (`GEN-2027W02-MON-52B9`):**
> *"Same mistake again on pads. Nobody’s at risk, but your fighter hasn’t clocked it. Do you stop the round or let them finish? What makes you change your call?"*

**Highlight sample (`GEN-2027W02-FRI-7CAE`):**
> *“Which session was that?” is usually the first reply when feedback lands in a separate chat. Here’s what a conversation linked to the session looks like in UNLXCK.*

**Notes:**
- `history.py` flagged `TUE-120F` (`STORY-OTW-001`) and `SAT-4665` (`STORY-COACH-001`) as expected because both intentionally reuse the static `ONE TO WATCH` / `COACH SPOTLIGHT` Story templates.
- All discovered external candidates preserve `source_type`, `source_url`, and `rights_status="review_required"` — zero AI-generated humans, and manual swapping/uploading/cropping remain independent of text and layout.

---

## 4. Exact IONOS Update Command

Add `OPENAI_API_KEY`, `TAVILY_API_KEY`, and `CONTENT_LLM_MODEL=gpt-6.2-sol` to `/opt/unlxck-content/.env`, then run:

```bash
cd /opt/unlxck-content-src && git pull origin Main && docker build -f content/Dockerfile --build-arg UID=1000 --build-arg GID=1000 -t unlxck-content:1.0 . && cd /opt/unlxck-content && docker compose up -d --force-recreate && docker compose ps
```

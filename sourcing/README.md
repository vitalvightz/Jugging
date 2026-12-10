# Coach sourcing

Replaces the manual coach research that filled the **UNLXCK OS — Coaches CRM** in Notion.
Each run finds coaches, checks them with OpenAI web search, removes anyone UNLXCK already has,
and adds the qualified ones to the CRM for a quick human approval. The live outreach sender
(`outreach/`) then messages approved coaches exactly as before.

## Flow

1. **Discover**: OpenAI Responses API with the `web_search` tool runs one search per
   sport x location x template (`config.toml`), least recently used first, and returns up to 10
   coaches with an Instagram handle and the page that showed it.
2. **De-duplicate** (before spending a research call): the handle is skipped if it is in
   - the Coaches CRM, any status (so Not Interested coaches never come back),
   - the athlete CRM,
   - the sender's journal (`sends` and `suppression`), read-only,
   - `sourcing.db` (rejected less than `recheck_rejected_after_days` ago, or already added),
   - or the coach's name is already in the Coaches CRM.
3. **Qualify**: a second web-search call returns strict JSON: handle proof, country, city, sport,
   role, proof of competitive fighters with a date, last activity date, decision-maker, red flags,
   confidence. The model researches; **code decides** (`research.decide`). A coach passes only if
   - the country is in `countries` (UK plus English-speaking countries),
   - sport and role are known, and they are a decision maker,
   - the handle proof and competitive proof URLs came back from the web search (not invented),
   - competitive proof is under `evidence_max_age_days` old and activity under `activity_max_age_days`,
   - there are no red flags (memorial account, recreational only, promoter, wrong handle and so on),
   - confidence is at least `min_confidence`, and the handle the model checked is the one asked about.
4. **Re-check Notion** for the handle just before writing.
5. **Write** a page with Status **Review**, the standard Draft DM, sport, Instagram URL and the
   evidence in Notes. The sender only reads **To Contact**, so nothing is messaged until a person
   moves the coach to To Contact.

Every run writes a JSONL report to `/data/reports/` listing each coach as added, qualified,
rejected (with reasons) or skipped (with the duplicate source).

## Audit existing coaches

```
python -m sourcing.run audit --status "To Contact"            # report only
python -m sourcing.run audit --status Contacted --limit 50    # pending follow-ups
python -m sourcing.run audit --status "To Contact" --apply    # with dry_run = false: failures -> Not Interested
```

`--apply` prepends the reasons to Notes and keeps the old note. Not Interested is a terminal status
for the sender, so it stops messaging those handles.

## Deploy on the VPS (needs Vital's go)

1. Add the **Review** option to the Coaches CRM `Status` property, and a Notion view that filters on it.
2. In `~/unlxck-outreach`: add `OPENAI_API_KEY=...` to `.env`, copy `sourcing/config.toml` to
   `sourcing.toml`, `mkdir sourcing-data`, rebuild the image (`docker build -f outreach/Dockerfile -t unlxck-outreach:2.0 .`).
3. Dry run: `docker compose --profile sourcing run --rm sourcing run` and read the report.
4. Live: set `dry_run = false` in `sourcing.toml`, then
   `docker compose --profile sourcing run --rm sourcing run --write`.
5. Daily at 07:00 London with the deploy user's crontab (no sudo):
   `0 7 * * * cd ~/unlxck-outreach && docker compose --profile sourcing run --rm sourcing run --write >> sourcing-data/cron.log 2>&1`

Rollback: remove the cron line. Pages it created carry "Sourced automatically" at the start of Notes.

## Cost control

`max_openai_calls` caps calls per run (default 220: about 20 discovery and 200 qualification calls).
The run stops at `daily_target` added coaches or when the budget is spent, whichever comes first.

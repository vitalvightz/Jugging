# Coach and athlete sourcing

Replaces the intern's prospect research for the **Coaches CRM** (50 qualified coaches a day) and the
**Outreach Dashboard** (25 qualified adult boxers a day), within a hard £20 a month API cap. It is a separate
compose project. It never logs in to Instagram and never touches the sender, the follow worker or discovery.

## Workflow

1. **Discover.** Read profiles the existing Instagram discovery service already stored (its `athletes.db`,
   mounted and opened read-only). Discovery's seed accounts decide who is found. UNLXCK's own connections
   come first. Private and blacklisted profiles are skipped, and a bio must mention a combat-sport keyword.
2. **Check duplicates** before anything is paid for: both CRMs (any status), the sender journal and past research.
3. **Analyse.** Where Meta's official Business Discovery API is configured (`IG_GRAPH_TOKEN`, `IG_USER_ID`),
   recent posts of professional accounts are added. GPT-6 Luna reads profiles in batches of 15 and must quote
   the bio or a caption for every claim. Code checks each quote and applies the SOP rules (`research.decide`):
   - coaches (Coach Sourcing Playbook): coach role, combat sport, proof their fighters compete;
   - athletes (Athlete Outreach SOP): any combat sport (widened from boxing only on 10 Dec), under 10k followers, competing or training evidence and one
     specific hook for **Personalised DM Angle**;
   - quoted under-18 signs, fan/media/brand pages, recreational-only or a stated country outside
     GB IE US CA AU NZ disqualify;
   - with posts, one must be from the last 90 days. Without posts the record says "activity unverified".
4. **Notion, held for approval** (live only): coaches get Status **Review** and the standard Draft DM;
   athletes get Stage **Review Hold**. Notes hold the bio, the quotes, the source and what to check at review.

Verdicts: **qualified**, **insufficient** (something not shown; rechecked after 30 days, never written) and
**disqualified** (rechecked after 180 days).

## Spending

Every Luna call is recorded in `sourcing.db` (`spend`) at its real cost from the returned token usage. Before
each call the worst case is checked against `monthly_cap_gbp` × `usd_per_gbp`. At the cap, research stops for
the month; no rule is relaxed. Meta's API is free.

## Commands

```
python -m sourcing.run run [--max-profiles N]   # dry run: analyse and report, no Notion writes
python -m sourcing.run run --write              # live: also needs dry_run = false in config.toml
python -m sourcing.run status                   # month-to-date spend and verdict counts
```

Each run writes `data/reports/run-*.jsonl` (one line per profile: verdict, missing, bio, evidence) and prints
a summary. A lock file stops two runs overlapping; crashed or stopped runs are still recorded in `runs`.
Qualified results from a dry run are written by the next live run within 14 days, without paying again.

## Deploy (only after Vital approves the dry-run results)

```
mkdir -p ~/unlxck-sourcing/data && cd ~/unlxck-sourcing
cp <repo>/sourcing/compose.yaml <repo>/sourcing/config.toml .
# .env (chmod 600): NOTION_TOKEN, OPENAI_API_KEY, DEPLOY_UID, DEPLOY_GID,
#   OUTREACH_DATA=~/unlxck-outreach/data, INSTAGRAM_DIR=~/unlxck-instagram, optional IG_GRAPH_TOKEN, IG_USER_ID
docker build -f <repo>/sourcing/Dockerfile -t unlxck-sourcing:1.0 <repo>
docker compose run --rm sourcing run --max-profiles 60     # dry run
```

Then add the Coaches CRM **Review** status option, set `dry_run = false`, and add a cron line. Rollback:
remove the cron line. Every page it creates starts its Notes with "Sourced automatically".

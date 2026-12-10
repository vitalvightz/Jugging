# Coach and athlete sourcing

Replaces the manual prospect research for the **Coaches CRM** (50 qualified coaches a day) and the
**Outreach Dashboard** (25 qualified adult combat athletes a day), within a hard £20 a month API cap.
It is a separate compose project: it never touches the sender, the follow/unfollow worker or discovery.

## How it finds and checks people

1. **OpenStreetMap** (free, ODbL): combat gyms around each city in `config.toml`, least recently searched first,
   through public Overpass mirrors tried in order. A failed city is logged and skipped, never cached.
2. **Gym websites** (free): the home page plus up to 3 team, coach, fighter or results pages. robots.txt is
   respected, 1 request per second per site. Instagram links are marked in the text as `[instagram:@handle]`.
3. **Duplicates are removed before anything is paid for.** Skipped: handles in either CRM (any status), the
   sender journal (sent or suppressed), past research (qualified or recently checked), or a name already in a CRM.
4. **Instagram Graph API** (free, optional): Business Discovery adds bio, follower count and recent post dates
   for professional accounts. Set `IG_GRAPH_TOKEN` and `IG_USER_ID`. Without them this step is skipped.
5. **GPT-6 Luna** reads only those pages (one call per gym) and must quote them for every claim.
6. **Code decides** (`research.decide`). A quote must appear word for word in the page. A date counts only if
   its year is printed near the quote. A handle counts only if a page showed it. Then:
   - **qualified**: identity, role, competitive proof (≤ 365 days), activity (≤ 90 days) and, for athletes,
     adult status and a hook are all evidenced, in UK, IE, US, CA, AU or NZ;
   - **disqualified**: a verified quote shows a disqualifier (memorial, under 18, recreational only...) or the
     gym is outside the allowed countries;
   - **insufficient**: anything unverified. Rechecked after 30 days, never written to Notion.
7. **Paid web search** is a last resort for a single missing item (competitive proof or activity). The page
   it names is fetched and its quote checked like any other. It is capped at 20% of the monthly budget.
8. **Notion** (live only), held for approval:
   - coaches: Status **Review**, standard Draft DM, evidence in Notes. Approve by setting **To Contact**.
   - athletes: Stage **Review Hold**, Personalised DM Angle = the dated hook, Source "Gym or promotion",
     evidence in Notes. Approve by setting **AI Queue** (the existing worker then drafts the DM).

## Spending

Every OpenAI call is recorded in `sourcing.db` (`spend`) at its real cost, from the token usage OpenAI
returns and the published GPT-6 Luna prices. Before each call the worst case is checked against the
monthly cap (`monthly_cap_gbp` × `usd_per_gbp`). Once the cap would be passed, research stops for the
month. It never relaxes a rule to find more people.

## Commands

```
python -m sourcing.run run [--max-gyms N]   # dry run: research and report, no Notion writes
python -m sourcing.run run --write          # live: also needs dry_run = false in config.toml
python -m sourcing.run status               # month-to-date spend and verdict counts
```

Every run writes `data/reports/run-*.jsonl`, with one line per prospect including its verdict, what is
missing and the evidence. It also prints a summary with yield, spend, cost per qualified prospect,
runtime and peak memory. A lock file stops two runs overlapping.
Qualified results from a dry run are written by the next live run within 14 days, without paying again.

## Deploy (only after Vital approves the dry-run results)

```
mkdir -p ~/unlxck-sourcing/data && cd ~/unlxck-sourcing
cp <repo>/sourcing/compose.yaml <repo>/sourcing/config.toml .
# .env: NOTION_TOKEN=... OPENAI_API_KEY=... (optional IG_GRAPH_TOKEN, IG_USER_ID); chmod 600 .env
# also DEPLOY_UID, DEPLOY_GID and OUTREACH_DATA=~/unlxck-outreach/data
docker build -f <repo>/sourcing/Dockerfile -t unlxck-sourcing:1.0 <repo>
docker compose run --rm sourcing run --max-gyms 15     # dry run
```

Then add the Coaches CRM **Review** status option, set `dry_run = false`, and add a cron line. Rollback:
remove the cron line. Every page it creates starts its Notes with "Sourced automatically".

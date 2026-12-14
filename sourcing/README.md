# Coach and athlete sourcing

Replaces the intern's prospect research for the **Coaches CRM** (50 qualified coaches a day) and the
**Outreach Dashboard** (25 qualified adult boxers a day), within a hard £20 a month API cap. It is a separate
compose project. It never logs in to Instagram and never touches the sender, the follow worker or discovery.

## Workflow

1. **Discover.** Read profiles the existing Instagram discovery service already stored (its `athletes.db`,
   mounted and opened read-only). Discovery's seed accounts decide who is found. Commercial and partner clues move coach bios up the queue. Private and blacklisted profiles are skipped, and a bio must mention a combat-sport keyword.
2. **Check duplicates** before anything is paid for: both CRMs (any status), the sender journal and past research.
3. **Analyse.** Where Meta's official Business Discovery API is configured (`IG_GRAPH_TOKEN`, `IG_USER_ID`),
   recent posts of professional accounts are added. GPT-6 Luna reads profiles in batches of 10 and must quote
   the bio or a caption for every claim. Code checks each quote and applies the SOP rules (`research.decide`):
   - coaches and partners must meet the distribution rules below,
   - athletes (Athlete Outreach SOP): any combat sport (widened from boxing only on 10 Dec), competing or training evidence and one
     specific hook for **Personalised DM Angle**;
   - quoted under-18 signs, fan/media/brand pages, recreational-only or a stated country outside
     GB IE US CA AU NZ disqualify (the country limit does not apply to partners),
   - with posts, one must be from the last 90 days. Without posts the record says "activity unverified".
4. **Notion** (live only): coaches get **To Contact** at 30+ or **Review** below 30 and a matched Draft DM;
   athletes get Stage **Review Hold**. Notes hold the bio, the quotes, the source and what to check at review.

Verdicts: **qualified**, **insufficient** (something not shown; rechecked after 30 days, never written) and
**disqualified** (rechecked after 180 days).

## UNLXCK distribution strategy · 14 December 2026

Keep existing CRM leads. Test two separate routes to growth. A customer can pay to manage a squad.
A partner can put a trial in front of several coaches. Neither score proves demand.

### V5 hybrid sourcing

Run Instagram (`run`) and web (`campaign`) independently with the same data directory and CRM.
Both use the same scores and drafts. For qualified coaches, a lane score of 30+ earns a
**To Contact** status, eligible for the live sender. Lower scores earn **Review**. Web leads can qualify without Instagram.
Instagram ranks specialist bios earlier, without awarding points for the seed itself.

### Web campaign

Run `python -m sourcing.run campaign --limit 100` to test up to 100 prospects in a separate
`campaign-*.jsonl` report. The default is 25. One slot is one candidate, not an assurance of a match.
The UTC date rotates markets, sports and search terms. The campaign covers boxing, MMA, Muay Thai,
kickboxing and related S&C. Mixed-sport coaches remain eligible for their work in those sports. The 100-slot allocation is 25 commercial S&C,
20 online or hybrid, 25 national or federation, 15 fight team, 10 educator or consultancy and 5 agency.
Short runs use a moving window over that schedule. Check targets versus found for gaps.
The mix is for web discovery only. Instagram sourcing remains independent.

Commercial searches rotate the US, UK, Australia, Canada, Ireland, New Zealand and UAE. Partner
searches cover Pakistan, Kazakhstan, Uzbekistan, India, Philippines, South Africa, Thailand, Nigeria,
Indonesia and Azerbaijan. Search markets are hints. Actual country stays unknown without evidence.
The web campaign also accepts UAE customers. Named software in a query never counts as proof of use.

V4.2 rotates across segments before repeating any. After the initial searches it tries up to two
contact searches for promising candidates and one refill per underfilled segment. At a limit of 100
this allows at most 20 initial searches, two contact searches and six refills. Page checks also cost
tokens. The reported counts cover attempts and do not guarantee unique or qualifying matches.

Use `python -m sourcing.run replay` to rescore the last 30 days of dry-run reports without network
access or writes. Each output row is a sighting. Deduplicate by identity when measuring yield.
Promising and Research web campaign leads go to Notion Review on live writes. Earlier reports
without a live flag are dry-run only. Dry and live history are separate. Recent evidence can supplement
commercial signals only with an exact Instagram handle and compatible name. It cannot supply role,
contact, roster or age. Check attached historical URLs for changes. A priced plan with a free trial
counts as paid. A free offer alone does not.
The campaign stops early when the next call could exceed the estimated $0.75 run budget
or the remaining monthly allowance. Existing configs without campaign_cap_usd use the same default. GPT-6 Luna checks public page text against the proposed identity and extracts professional
contacts. Only literal matches on a cited page are retained. Social sites are searched via public
indexes only. The reader skips redirects, non-HTML responses and inaccessible pages. These gaps
can reduce yield. Review identity, contact ownership and role attribution, especially on staff lists.

Both scores are reported. The person's role determines which threshold applies. Verified intent
takes precedence over job title when drafting. A qualified web lead needs supporting quotes and a
professional contact. Review can hold incomplete leads, including leads with no score or contact. A shared email or exact name can
suppress different people. Changed names with no shared identifiers can still slip through.
Previously checked unqualified name/page pairs are held for the configured research interval.
Campaign dry runs require explicit import. Live inserts are tracked by name, Instagram, email and LinkedIn.

`campaign --write` with `dry_run = false` can add web leads to Coaches CRM. The command creates
new pages, capped by the coach target per invocation. Both scores, sources, contacts, roster
and authority go into Notes. Use Personalised DM Angle and Draft DM for outreach. Instagram stays
blank without an evidenced handle. No existing records are edited. The original `web` command below
remains a research-only diagnostic. Run campaign and Instagram against the same deployed data volume
to share the lock and monthly budget. Do not schedule a second full coach target by accident.

### Saved leads

* `python -m sourcing.run import-review` previews deduplicated Qualified, Promising and Research leads from the last 30 days
  of dry-run reports against the live CRM and sender history. It makes no AI calls. Add `--write`
  with `dry_run = false` to create new rows using the same 30-point rule. Existing records stay unchanged.
* `python -m sourcing.run recover-contacts --limit 2` optionally uses the search budget for up to two
  named, promising leads rather than broad discovery. It saves results for replay and never writes
  to Notion. The page reader still requires readable supported HTML for evidence extraction.
* Paid coaches explicitly serving clients worldwide bypass the commercial country limit. Institutional
  contacts are still eligible worldwide. Verified national and federation roles get priority without
  adding points or assuming authority. Tracking parameters and fragments are ignored for source deduplication.

### Research the Review queue

`python -m sourcing.run research-review --limit 6` previews targeted web research for Notion's
Coaches CRM Review rows. Add `--write` with `dry_run = false` to update the same pages and move
qualified coaches scoring 30+ to To Contact. Leads that still need proof stay in Review.
The command uses the campaign and monthly spend caps. Live attempts wait seven days before rechecking
the same Review row. Schedule the command separately from discovery if you want it to run unattended.

Use `--report /data/reports/run-YYYYMMDD-HHMMSS.jsonl` or a campaign report to preview research on a
saved batch without consulting or updating Notion. Repeat `--report` for both channels in one run.
Previews may spend on targeted search and write their findings to `review-*.jsonl`.

### Discovery checks

Run `python -m sourcing.run run --coaches-only --max-profiles 60` for a dry run of coach-like bios.
This is a keyword filter, so some athletes will still appear. Check graph_enabled, with_posts and
instagram_graph_calls separately. Both IG_GRAPH_TOKEN and IG_USER_ID must be set in the runtime .env
for Meta post lookups. A pathway coach or national programme lead can merit research without proof
of direct purchasing power. A club affiliation alone is insufficient.

Run `python -m sourcing.run web --report /data/reports/run-YYYYMMDD-HHMMSS.jsonl --limit 8`
to recheck up to two missed programme leads from a previous report and search six independent channels.
Omit --report to search independently. Use --sport for boxing, MMA, Muay Thai or kickboxing and --market for another market. Defaults are boxing and UK. Vary markets and sports between runs.
The command uses the existing OpenAI key with GPT-6 Luna web search and records estimated spend.
Web runs are opt-in. The test database has a separate spend ledger from live.

Read web-*.jsonl in reports. Each row has a source URL, proposed lane and role, and research notes.
Public LinkedIn results depend on indexing. No login or private profile access. A source URL must
occur in search results or citations. A matching URL does not verify a claim or a handle match.
Check identity, current position, reach and who can approve a pilot before outreach. Names are
deduplicated within the run and against CRM names, not across web reports. Leads without Instagram
remain visible in this report. Web results never enter the sender, Notion or cached promotion queue.

* Relevant coaches can enter Review with a verified role and combat evidence, even at zero points.
  Small or unknown rosters, missing prices and unproven buying authority do not block Review.
  Keep kids-only and recreational-only exclusions. Web leads require a professional contact to qualify.
  Points are paid offer 20, 10+ competitors 20, remote or hybrid 15, authority 15, tracking 10,
  demand or growth 10 and elite competitors 10.
* Partners worldwide need a relevant combat role.
  Points are multi-club reach 25, trial authority 25, development 20, competition network 15,
  partnerships 10 and public contact 5.
* Scores rank prospects. 70+ marks priority. There is no minimum score for Review.
  Existing sport, geography, duplicate and activity checks still apply.
* Use the strongest supported angle first. Capacity, existing software, PDFs and expansion
  precede partner role, large squads, coaching model, team type and sport. Use a short question or a sample week.
  No fabricated praise, savings, scarcity or pressure to book a call. Keep warm replies personal.
* Compare qualified conversations, trials started, squads still active after four weeks and willingness
  to pay by segment. For partners count introductions and pilots. Validate before scaling volume.

The model labels claims. Code checks quote presence and keywords, not the truth of a bio or actual
purchasing authority. Review the report's fit, evidence and draft before changing rollout settings.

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

# UNLXCK Instagram outreach sender

This replaces the five Power Automate Desktop flows: athlete outflow, athlete follow-ups, 3B warm nudges, coach outflow and coach follow-ups. Notion stays the CRM. A SQLite journal on the VPS is the duplicate guard. Status: **built and tested offline only. Not deployed.**

| File | Purpose |
|---|---|
| `run.py` | CLI and runner: one DM per tick, with priority, quotas, reply checks, the send, verification and the Notion write |
| `journal.py` | SQLite journal, crash recovery, quotas, holds, replies, suppression |
| `campaigns.py` | The five campaigns: Notion queue, eligibility, copy, CRM write. Ported from the PAD flows; reuses `tools/sync_notion_followups.py` |
| `instagram.py` | Instagram access: resolve, thread read, pending requests, like, send, verify |
| `browser.py` | Chromium client behind `instagram.py`: own persistent profile, web JSON reads, UI send/like, halts on login/challenge pages |
| `login.sh` | manual login (password + 2FA) on a noVNC screen reached through an SSH tunnel |
| `account.py` | Shared halt file and account lock, plus error classification (prospect vs account) |
| `history.py` | Imports the six PAD logs byte-for-byte, takes a Notion snapshot and classifies legacy records |
| `vps-patch/` | `account_halt.py` plus `worker.py.patch` and `discovery.py.patch` for `~/unlxck-instagram` (not applied) |
| `config.toml`, `Dockerfile`, `compose.yaml` | Configuration and a separate compose project (`unlxck-outreach`) |

## Safety rules

- **Send status.** Each send moves through `reserved → attempted → api_accepted → verified`.
  - `verified` means the message ID returned by Instagram was read back in that user's own one-to-one thread, from us, with our text. It does **not** mean delivered or read.
  - Only `verified` sends update Notion.
  - A crash, error or missing message makes the send `uncertain`. Uncertain sends are never retried automatically.
  - `reconcile` looks for the exact text in the thread after the reservation time, using a message ID that no other row has claimed. It never sends anything.
  - `reconcile` and `resolve-send` only update the local journal. They write to Notion only with `--write`, which itself needs `dry_run = false`. A dry run never writes to Notion.
  - A reply note counts as written only after a Notion read-back shows it. Otherwise it is retried, and the marker check stops it being added twice.
- **One first DM per person.** The database enforces at most one first DM per handle and per Instagram user ID, across athletes and coaches. On top of that:
  - every legacy PAD record blocks that step for that person;
  - legacy uncertain or conflict records also block later steps until a person resolves them.
- **Replies.** Before every send, the sender checks:
  - the user ID is unchanged;
  - no message from the recipient after our last outbound message;
  - no pending message request from them;
  - for a first DM, no earlier conversation.

  A reply is recorded once in Notion `Notes` with the marker `[outreach] Instagram reply detected … (msg <id>)`. The stage is never changed, because the server sync owns `First Reply Confirmed At`. A reply blocks all four cold campaigns for that person. It does not block 3B; 3B is held only by a reply after our latest message.
- **Suppression.** One suppression list applies to all five campaigns. It is fed from:
  - athletes in Rejected, Inactive or Screened Out;
  - coaches in Not Interested, Replied, Demo Booked or Pilot Agreed;
  - `suppress HANDLE REASON`.
- **Unavailable prospects.** A deleted, renamed, missing or private profile, or one with DMs closed, is logged and held locally. The sender skips it and continues. It never triggers the shared halt and never writes to Notion.
- **Shared halt.** These conditions write `shared/account.halt`:
  - login or 2FA required;
  - any challenge or captcha;
  - feedback or spam blocks;
  - please-wait, rate-limit, throttle or forbidden responses;
  - suspension or sentry block;
  - any error the sender does not recognise (fail closed);
  - three network failures in a row (connection reset or timeout). A single network failure only stops that tick, and the next tick retries. If it happened during a send, that send stays `uncertain`.

  While the file exists, the sender stops, and so do `worker.py` and `discovery.py` once patched. It stays until a person checks the account and runs `resume`. The sender and the follow/unfollow worker share `shared/account.lock`, so a DM and a follow action never run at the same moment. Discovery honours the halt but deliberately does **not** take the lock. Its runs last up to an hour of read-only profile lookups, and holding the lock that long would block DMs for the whole run.
- **Coach follow-ups.** They use Vital's two Notion formulas: due 3 days after `Last Contacted`, with one fixed approved message. The sender recomputes both and only sends when Notion's `Follow-Up Due` and `Copy Follow-Up` agree. The campaign switch stays off until Vital approves.

## Configuration (`config.toml`)

| Setting | Value |
|---|---|
| Daily cap | 75, shared by all campaigns |
| Ramp | 40 on days 1-3, 55 on days 4-7, then 75. After any warning, the cap holds at the last level that had no warning |
| Window | 09:00-21:00 Europe/London |
| Spacing | random gaps of 3-8 minutes, at most 8 per hour |
| Priority | 3B → athlete follow-ups → coach follow-ups → athlete first DMs → coach first DMs |
| Campaign switches | each campaign can be turned on or off |
| Like | the 4th post, before first DMs only |
| Dry run | on by default |

## History and go-live gate

Each log line is stored as its exact bytes, including CRLF and any BOM. The stored lines rebuild each file byte-for-byte, and this is checked against the file's SHA-256. `--live` is refused until all six logs are imported, every line has parsed, every file rebuilds exactly, and a Notion snapshot has been classified after the last import. `status` shows what is still blocking.

## Tests

```
python -m pytest tests/test_outreach.py -q
OUTREACH_LEGACY_LOGS=/path/to/logs python -m pytest tests/test_outreach.py -k real -s   # real PAD logs
```

## Deployment plan (only after Vital approves)

1. **Backups.** Copy `~/unlxck-instagram` (`athletes.db`, `session.json`, `worker.py`, `discovery.py`) and the six PAD logs to a dated folder.
2. **Folders.** On the VPS, as `unlxck-deploy`:
   - `mkdir -p ~/unlxck-instagram/shared ~/unlxck-outreach/data/legacy-logs`
   - `touch ~/unlxck-instagram/shared/account.lock && chmod 666 ~/unlxck-instagram/shared/account.lock`
   - copy the PAD logs into `data/legacy-logs/` (read-only, `chmod 444`).
3. **Build.** From the repo checkout: `docker build -f outreach/Dockerfile --build-arg UID=$(id -u) --build-arg GID=$(id -g) -t unlxck-outreach:1.0 .`
4. **Deploy folder.**
   - Copy `outreach/compose.yaml` and `outreach/config.toml` into `~/unlxck-outreach/`.
   - Create `.env` with `NOTION_TOKEN`, `DEPLOY_UID`, `DEPLOY_GID` and `INSTAGRAM_DIR=/home/unlxck-deploy/unlxck-instagram`.
   - Leave `OUTREACH_LIVE` unset.
5. **History.**
   - `docker compose run --rm sender python -m outreach.run import-history`
   - `docker compose run --rm sender python -m outreach.run snapshot` (read-only Notion)
   - Review the `uncertain` and `conflict` counts with Vital.
6. **Log in (and re-login whenever needed).** On the VPS: `docker compose --profile login run --rm --service-ports login`. On the laptop: `ssh -L 6080:127.0.0.1:6080 unlxck-deploy@<vps>`, open http://localhost:6080/vnc.html, enter the screen password the command printed, then log in to Instagram with the 2FA code. The profile lives in `data/browser-profile/` (mode 700) and is separate from `~/unlxck-instagram/session.json`. Check with a read-only probe: `docker compose run --rm sender xvfb-run -a python -m outreach.run probe <handle>`.
7. **Patch the worker.**
   - Copy `vps-patch/account_halt.py` into `~/unlxck-instagram/`.
   - Run `patch -p1 < worker.py.patch` and `patch -p1 < discovery.py.patch`. The patches add halt checks and the account lock only.
   - Restart with `docker compose -p unlxck-instagram up -d`.
8. **Dry run.** Run `docker compose up -d`. The loop prints the plan from Notion and sends nothing. Compare one day of plans with what PAD would send.
9. **Stop PAD.** Pause the PAD flows (keep them installed) so the two systems never send at the same time.
10. **Go live (Vital's approval).**
    - Set `dry_run = false` in `config.toml` and `OUTREACH_LIVE=--live` in `.env`, then run `docker compose up -d`.
    - Start with one campaign switched on.
    - Watch `status` and the first sends in Instagram and Notion.

## Rollback plan

- **Stop sending.** Either:
  - run `docker compose -p unlxck-outreach stop`; or
  - run `python -m outreach.run halt "manual stop"`, which also pauses the follow/unfollow worker.
- **Restore the worker.**
  - Run `patch -R -p1 < worker.py.patch` and `patch -R -p1 < discovery.py.patch`, or copy the backups back.
  - Delete `account_halt.py` and `shared/`.
  - Restart `unlxck-instagram`.
- **Notion.** Every Notion write stores the previous values in `sends.crm_previous_values` or `replies.crm_previous_values` (JSON per field), so any page can be restored. No page is deleted and no stage is changed by reply detection.
- **Resume PAD.** Keep `journal.db`. Before restarting a PAD flow, export the sender's verified sends so PAD's logs and Notion exclude those people. Otherwise PAD only sees Notion.
- **Keep the journal.** Never delete `journal.db`: it is the only guard for uncertain sends. Back it up off-host with `sqlite3 journal.db ".backup …"`.

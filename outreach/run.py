"""UNLXCK outreach sender: one DM per tick, highest-priority due prospect first.

    python -m outreach.run tick                 # dry run: what would be sent now (no --live)
    python -m outreach.run loop --live          # the container's long-running loop
    python -m outreach.run status | reconcile | halt REASON | resume | suppress HANDLE REASON
    python -m outreach.run import-history | snapshot | resolve-send ID sent|not_sent | release ...

Order of one send: Notion re-fetch and eligibility -> legacy and journal checks ->
Instagram user ID and thread (reply detection) -> optional like -> reserve -> send ->
read the message ID back in that user's thread -> Notion PATCH -> read-back.
"""
import argparse
import json
import random
import signal
import sys
import time
import tomllib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import account, history, journal, netcheck
from .account import Halted, account_lock, classify, write_halt
from .instagram import utc
from .campaigns import CAMPAIGNS, HANDLE_FIELD, TERMINAL, Skip, profile_handle, snapshot
from .notion import Notion, page_id as norm_page, sync, text as prop_text

HERE = Path(__file__).resolve().parent


def load_config(path=HERE / "config.toml"):
    with open(path, "rb") as handle:
        return tomllib.load(handle)


class Runner:
    def __init__(self, config, db, notion, instagram=None, clock=None, rng=None, log=print, live=False,
                 online=None):
        self.config, self.db, self.notion, self.ig = config, db, notion, instagram
        self.online = online or netcheck.online  # tests pass a fake
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.rng = rng or random.Random()
        self.log, self.live = log, live
        self.zone = ZoneInfo(config.get("timezone", "Europe/London"))
        self.shared = config["paths"]["shared"]
        self.ig_checks = 0
        self._suppression_refreshed_at = None
        history.setup(db)

    # --- account safety ---------------------------------------------------------
    def halt(self, reason):
        write_halt(self.shared, reason, "outreach")
        journal.account_event(self.db, "halt", reason, self.clock())
        self.log(f"HALT: {reason}. All Instagram jobs stop until `resume`.")

    def failure(self, error, what):
        """Shared halt for account problems; prospect problems are only logged."""
        name, kind = type(error).__name__, classify(error)
        names = {cls.__name__ for cls in type(error).__mro__}
        if "SessionUnreadable" in names:  # the worker's session.json mid-rewrite: not an account signal
            self.log(f"transient: {what}: {error}; session re-read next tick (no streak, no halt)")
            return "transient"
        # A network or unknown error while our own connection is down is not an account signal:
        # wait for the network (no streak, no shared halt). Named account errors still halt.
        if kind in ("transient", "halt") and not names & account.HALT_ERRORS and not self.online():
            self.log(f"offline: {what}: {name}; network unreachable, waiting")
            return "offline"
        if kind == "transient":
            streak = int(journal.meta(self.db, "transient_streak") or 0) + 1
            journal.meta(self.db, "transient_streak", str(streak))
            if streak < self.config.get("transient_halt_after", 3):
                self.log(f"transient: {what}: {name} ({streak} in a row); retry next tick")
                return "transient"
            kind = "halt"
            name = f"{streak} network failures in a row (last {name})"
        if kind == "halt":
            self.halt(f"{name} during {what}")
            return "halt"
        self.log(f"skip: {what}: {name}")
        return "skip"

    # --- queue ------------------------------------------------------------------
    def refresh_suppression(self, force=False):
        now = self.clock()
        ttl = self.config.get("suppression_ttl_seconds", 300)
        if not force and self._suppression_refreshed_at is not None and ttl > 0:
            if (now - self._suppression_refreshed_at).total_seconds() < ttl:
                return
        with journal.tx(self.db):
            self.db.execute("DELETE FROM suppression WHERE source='notion_stage'")
        for source, (field, stages) in TERMINAL.items():
            query = {"or": [{"property": field, "select": {"equals": s}} for s in stages]}
            for item in self.notion.query(self.config["notion"][source], query):
                stage = prop_text(item["properties"], field)
                keys = [f"page:{norm_page(item['id'])}"]
                try:
                    keys.append(f"handle:{profile_handle(item['properties'], HANDLE_FIELD[source])}")
                except Skip:
                    pass
                for key in keys:
                    journal.suppress(self.db, key, f"{source} stage {stage}", "notion_stage", now)
        self._suppression_refreshed_at = now

    def candidates(self, campaign):
        now, rows, seen = self.clock(), [], {}
        only = {norm_page(p) for p in self.config.get("only_pages", [])}  # test sends: these pages only
        for item in self.notion.query(self.config["notion"][campaign.source], campaign.query):
            if only and norm_page(item["id"]) not in only:
                continue
            try:
                _, handle, _ = campaign.eligible(item, now, self.config)
            except Skip:
                continue
            rows.append(item)
            seen[handle] = seen.get(handle, 0) + 1
        # As the PAD exports did: a handle on two queued pages is skipped entirely.
        rows = [r for r in rows if seen[campaign.eligible(r, now, self.config)[1]] == 1]
        return sorted(rows, key=campaign.sort_key)

    def enabled(self):
        flags = self.config["campaigns"]
        return [CAMPAIGNS[n] for n in self.config["priority"] if flags.get(n)]

    def blocked(self, campaign, pid, handle, step, user_id=None):
        return (history.legacy_block(self.db, campaign.name, pid, handle, step)
                or journal.live_block(self.db, campaign.name, pid, step, handle, user_id))

    # --- one tick ---------------------------------------------------------------
    def tick(self):
        """Send at most one message. Returns 'sent', 'idle', 'wait', 'halt', 'busy', 'transient' or 'offline'."""
        if account.read_halt(self.shared):
            return "halt"
        if not self.online():
            return "offline"  # no Instagram or Notion calls while our connection is down
        if self.live:
            self.apply_pending()
        self.ig_checks = 0
        now = self.clock()
        reason = journal.quota_block(self.db, self.config, now, self.zone)
        if reason:
            self.log(f"wait: {reason}")
            return "wait"
        self.refresh_suppression()
        for campaign in self.enabled():
            for item in self.candidates(campaign):
                result = self.try_send(campaign, item)
                if result in ("sent", "halt", "busy", "transient", "offline"):
                    return result
                if self.ig_checks >= self.config.get("max_checks_per_tick", 5):
                    return "idle"  # bounded Instagram reads per tick; the rest wait for the next one
        return "idle"

    def try_send(self, campaign, item):
        pid, now = norm_page(item["id"]), self.clock()
        # Check local history/journal blocks using the queued snapshot before burning a live GET.
        try:
            pre_step, pre_handle, _ = campaign.eligible(item, now, self.config)
        except Skip as why:
            self.log(f"skip {campaign.name} {pid}: {why}")
            return "skip"
        pre_reason = self.blocked(campaign, pid, pre_handle, pre_step)
        if pre_reason:
            self.log(f"skip {campaign.name} @{pre_handle} step {pre_step}: {pre_reason}")
            return "skip"
        try:
            fresh = self.notion.get(pid)
            step, handle, text = campaign.eligible(fresh, now, self.config)
        except Skip as why:
            self.log(f"skip {campaign.name} {pid}: {why}")
            return "skip"
        reason = self.blocked(campaign, pid, handle, step)
        if reason:
            self.log(f"skip {campaign.name} @{handle} step {step}: {reason}")
            return "skip"
        if not self.live:
            self.log(f"PLAN {campaign.name} step {step} -> @{handle} ({len(text)} chars)")
            return "planned"
        try:
            with account_lock(self.shared, timeout=0):
                result, send_id = self._instagram(campaign, pid, handle, step, text)
        except TimeoutError:
            self.log("busy: the follow/unfollow worker or discovery holds the account")
            return "busy"
        except Halted as why:
            self.log(str(why))
            return "halt"
        if send_id:
            self.apply_notion(send_id)
        return result

    def hold(self, campaign, pid, step, handle, reason):
        """Prospect-specific: hold locally (until `release`), log, and move on."""
        journal.hold(self.db, campaign.name, pid, step, handle, reason, self.clock())
        self.log(f"skip @{handle}: {reason}")
        return "skip", None

    def _instagram(self, campaign, pid, handle, step, text):
        now = self.clock()
        self.ig_checks += 1
        try:
            user_id = self.ig.resolve(handle)
        except Exception as error:
            result = self.failure(error, f"resolving @{handle}")
            if result != "skip":
                return result, None
            return self.hold(campaign, pid, step, handle, f"profile unavailable ({type(error).__name__})")
        journal.meta(self.db, "transient_streak", "0")
        known = journal.known_user_id(self.db, pid, handle)
        if known and known != user_id:
            return self.hold(campaign, pid, step, handle, "Instagram user ID changed")
        reason = self.blocked(campaign, pid, handle, step, user_id)
        if reason:
            self.log(f"skip @{handle}: {reason}")
            return "skip", None
        try:
            thread = self.ig.thread(user_id)
            pending = self.ig.pending_from(user_id)
        except Exception as error:
            return self.failure(error, f"reading the thread with @{handle}"), None
        reply = None
        if pending is not None:
            reply = max(pending.messages, key=lambda m: m.timestamp)
        elif thread is not None:
            reply = self.ig.reply_after_last_outbound(thread, user_id)
        if reply is not None:
            if str(reply.user_id) == str(user_id):
                self.record_reply(campaign, pid, handle, user_id, step, reply)
            return "skip", None
        if step == 0 and thread is not None and thread.messages:
            return self.hold(campaign, pid, step, handle, "an earlier conversation exists")
        if step > 0 and thread is None:
            return self.hold(campaign, pid, step, handle, "no earlier thread found for a follow-up")
        if campaign.first and self.config.get("like_first_dms"):
            try:
                media = self.ig.like_fourth_post(user_id)
                if media:
                    with journal.tx(self.db):
                        self.db.execute("INSERT OR IGNORE INTO likes VALUES (?,?,?)",
                                        (str(media), handle, journal.iso(now)))
            except Exception as error:
                if self.failure(error, f"liking @{handle}") == "halt":
                    return "halt", None
        try:
            send_id = journal.reserve(
                self.db, campaign.name, pid, step, handle, user_id, text, now,
                extra_check=lambda: history.legacy_block(self.db, campaign.name, pid, handle, step))
        except (ValueError, journal.sqlite3.IntegrityError) as why:
            self.log(f"skip @{handle}: reservation refused: {why}")
            return "skip", None
        journal.update(self.db, send_id, now, status="attempted")
        gap = self.rng.uniform(*self.config["gap_minutes"])
        with journal.tx(self.db):
            journal.meta(self.db, "next_send_at", (now + timedelta(minutes=gap)).isoformat())
            if not journal.meta(self.db, "first_live_day"):
                journal.meta(self.db, "first_live_day", now.astimezone(self.zone).date().isoformat())
        try:
            message = self.ig.send(user_id, text)
        except Halted:
            # The halt check runs before the request is made, so nothing was sent.
            journal.update(self.db, send_id, self.clock(), status="resolved_not_sent",
                           note="account halted before the send request")
            raise
        except Exception as error:
            journal.update(self.db, send_id, self.clock(), status="uncertain",
                           note=f"send raised {type(error).__name__}")
            return self.failure(error, f"sending to @{handle}"), None
        sent_at = utc(message.timestamp)
        journal.update(self.db, send_id, self.clock(), status="api_accepted", message_id=str(message.id),
                       thread_id=str(message.thread_id or ""), sent_at=journal.iso(sent_at))
        try:
            found = self.ig.find_sent(user_id, text, now, message_id=str(message.id),
                                      thread_id=message.thread_id)
        except Exception as error:  # row stays api_accepted; `reconcile` checks it later
            return self.failure(error, f"verifying the message to @{handle}"), None
        if not found:
            journal.update(self.db, send_id, self.clock(), status="uncertain",
                           note="message ID not found in the recipient's thread")
            self.log(f"UNCERTAIN @{handle}: accepted by Instagram but not found in the thread")
            return "sent", None
        journal.update(self.db, send_id, self.clock(), status="verified", thread_id=str(found[0].id))
        self.log(f"sent {campaign.name} step {step} -> @{handle} (message {message.id})")
        return "sent", send_id

    # --- replies ----------------------------------------------------------------
    def record_reply(self, campaign, pid, handle, user_id, step, message):
        now = self.clock()
        at = utc(message.timestamp)
        journal.record_reply(self.db, str(message.id), pid, handle, user_id, campaign.name, step,
                             journal.iso(at), now)
        journal.hold(self.db, campaign.name, pid, step, handle, "recipient replied", now)
        self.log(f"reply from @{handle}: {campaign.name} step {step} held")
        self.note_reply(str(message.id))

    def note_reply(self, message_id):
        """Idempotent Notes marker; never changes the stage (the sync owns reply milestones)."""
        row = self.db.execute("SELECT * FROM replies WHERE message_id=?", (message_id,)).fetchone()
        if row is None or row["notion_noted_at"] or not self.live:
            return
        page = self.notion.get(row["page_id"])
        notes = sync.plain(page["properties"], "Notes")
        if f"msg {message_id}" not in notes:
            marker = (f"[outreach] Instagram reply detected {row['message_at'][:10]} (msg {message_id}); "
                      f"{row['campaign']} step {row['step']} held.")
            previous = journal.dumps(snapshot(page["properties"], ["Notes"]))
            with journal.tx(self.db):
                self.db.execute("UPDATE replies SET crm_previous_values=COALESCE(crm_previous_values, ?) "
                                "WHERE message_id=?", (previous, message_id))
            self.notion.patch(row["page_id"], {"Notes": sync.rich(notes + ("\n" if notes else "") + marker)})
            if f"msg {message_id}" not in sync.plain(self.notion.get(row["page_id"])["properties"], "Notes"):
                self.log(f"Notion read-back did not show the reply note for msg {message_id}; will retry")
                return  # not marked as noted; apply_pending retries, and the check above stays idempotent
        with journal.tx(self.db):
            self.db.execute("UPDATE replies SET notion_noted_at=? WHERE message_id=?",
                            (journal.iso(self.clock()), message_id))

    # --- Notion -----------------------------------------------------------------
    def apply_pending(self):
        for (send_id,) in self.db.execute("SELECT id FROM sends WHERE status='verified' AND "
                                          "notion_applied_at IS NULL").fetchall():
            self.apply_notion(send_id)
        for (message_id,) in self.db.execute("SELECT message_id FROM replies WHERE "
                                             "notion_noted_at IS NULL").fetchall():
            self.note_reply(message_id)

    def apply_notion(self, send_id):
        row = self.db.execute("SELECT * FROM sends WHERE id=?", (send_id,)).fetchone()
        if row["status"] != "verified" or row["notion_applied_at"] or not self.live:
            return False  # dry run never writes Notion; a live tick applies it later
        campaign, now = CAMPAIGNS[row["campaign"]], self.clock()
        sent_at = datetime.fromisoformat(row["sent_at"] or row["reserved_at"])
        props = self.notion.get(row["page_id"])["properties"]
        if not campaign.applied(props, row["step"], sent_at):
            if not campaign.can_apply(props, row["step"]):
                journal.update(self.db, send_id, now, note="HOLD: Notion changed after the send; update it by hand")
                self.log(f"Notion HOLD for send {send_id}: page changed after the send")
                return False
            patch = campaign.patch(row["step"], sent_at)
            if not row["crm_previous_values"]:  # first attempt only: the true pre-send values
                journal.update(self.db, send_id, now, crm_previous_values=journal.dumps(snapshot(props, patch)))
            self.notion.patch(row["page_id"], patch)
            props = self.notion.get(row["page_id"])["properties"]
            if not campaign.applied(props, row["step"], sent_at):
                journal.update(self.db, send_id, now, note="Notion read-back did not match")
                return False
        journal.update(self.db, send_id, self.clock(), notion_applied_at=journal.iso(self.clock()))
        return True

    # --- crash recovery -----------------------------------------------------------
    def reconcile(self):
        """Look for uncertain sends in their threads. Found -> verified. Never resends."""
        done = 0
        rows = self.db.execute("SELECT * FROM sends WHERE status IN ('uncertain','api_accepted') "
                               "AND user_id IS NOT NULL").fetchall()
        for row in rows:
            claimed = {r[0] for r in self.db.execute("SELECT message_id FROM sends WHERE message_id IS NOT NULL "
                                                     "AND id != ?", (row["id"],))}
            try:
                with account_lock(self.shared, timeout=60):
                    found = self.ig.find_sent(row["user_id"], row["text"], datetime.fromisoformat(row["reserved_at"]),
                                              exclude_ids=claimed, message_id=row["message_id"])
            except Exception as error:
                if self.failure(error, f"reconciling send {row['id']}") == "halt":
                    break
                continue
            if found:
                thread, message = found
                stamp = utc(message.timestamp)
                journal.update(self.db, row["id"], self.clock(), status="verified", message_id=str(message.id),
                               thread_id=str(thread.id), sent_at=journal.iso(stamp),
                               note=(row["note"] or "") + "; verified by reconcile")
                self.apply_notion(row["id"])
                done += 1
        return done


# --- CLI ------------------------------------------------------------------------------
def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default=str(HERE / "config.toml"))
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("loop", "tick"):
        sub.add_parser(name).add_argument("--live", action="store_true")
    for name in ("status", "resume", "import-history", "snapshot", "login", "health"):
        sub.add_parser(name)
    sub.add_parser("probe", help="read-only Instagram check: resolve, thread, requests").add_argument("handle")
    write_help = "also write the result to Notion (needs dry_run = false)"
    sub.add_parser("reconcile").add_argument("--write", action="store_true", help=write_help)
    sub.add_parser("halt").add_argument("reason")
    p = sub.add_parser("suppress")
    p.add_argument("handle")
    p.add_argument("reason")
    p = sub.add_parser("release")
    p.add_argument("campaign")
    p.add_argument("page_id")
    p.add_argument("step", type=int)
    p = sub.add_parser("resolve-send")
    p.add_argument("send_id", type=int)
    p.add_argument("outcome", choices=("sent", "not_sent"))
    p.add_argument("--message-id")
    p.add_argument("--write", action="store_true", help=write_help)
    p = sub.add_parser("resolve-legacy")
    p.add_argument("campaign")
    p.add_argument("value")
    p.add_argument("step", type=int)
    p.add_argument("sent_at")
    p.add_argument("note")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    data, shared = Path(config["paths"]["data"]), config["paths"]["shared"]
    db = journal.connect(data / "journal.db")
    now = datetime.now(timezone.utc)
    live = getattr(args, "live", False)
    write = getattr(args, "write", False)
    if (live or write) and config.get("dry_run", True):
        parser.error("--live/--write need dry_run = false in config.toml")
    if live and (reason := history.ready(db)):
        parser.error(f"live sending blocked: {reason}")
    if live and not (netcheck.proxy() and config.get("network", {}).get("blocked_egress")):
        # Only a home exit node may carry live DMs: the stand-in proxy or a missing route leaves
        # from the VPS IP, so they can only ever run a dry run.
        parser.error("live sending blocked: needs OUTREACH_PROXY and blocked_egress (the VPS IP) in config.toml")

    def instagram(browser=False):
        from .instagram import Instagram
        return Instagram(data / "browser-profile", shared, username=config["instagram_username"],
                         session_path="" if browser else config.get("instagram_session", ""))

    if args.cmd == "login":
        # Run through outreach/login.sh: a person logs in (password + 2FA) on the shared screen.
        client = instagram(browser=True).client  # never the shared instagrapi session
        try:
            user_id = client.login()
            who = client._api(f"/api/v1/users/{user_id}/info/")["user"]["username"]
        finally:
            client.close()
        if who.lower() != config["instagram_username"].lower():
            print(f"Logged in as @{who}, expected @{config['instagram_username']}: not used.")
            return 1
        print(f"Logged in as @{who}. Browser profile saved. Run `resume` if the account was halted.")
    elif args.cmd == "probe":
        ig = instagram()
        try:
            with account_lock(shared, timeout=60):
                handle = args.handle.lower().lstrip("@")
                user_id = ig.resolve(handle)
                thread = ig.thread(user_id)
                pending = ig.pending_from(user_id)
                print(json.dumps({"me": ig.me, "handle": handle, "user_id": user_id,
                                  "thread_messages": len(thread.messages) if thread else None,
                                  "from_us": sum(ig._ours(m) for m in thread.messages) if thread else 0,
                                  "pending_request": pending is not None}, indent=2))
        finally:
            ig.close()
    elif args.cmd == "health":
        beat = journal.read_heartbeat(data)
        age = (now - datetime.fromisoformat(beat["at"])).total_seconds() if beat else None
        print(json.dumps({"heartbeat": beat, "age_seconds": age}))
        return 0 if age is not None and age < 20 * 60 else 1
    elif args.cmd == "status":
        print(json.dumps({"halt": account.read_halt(shared), **journal.status_summary(db),
                          "network": journal.read_heartbeat(data),
                          "history_reconciled_at": journal.meta(db, "history_reconciled_at"),
                          "live_blocked_by": history.ready(db)}, indent=2))
    elif args.cmd == "halt":
        Runner(config, db, None).halt(args.reason)
    elif args.cmd == "resume":
        print("halt cleared" if account.clear_halt(shared) else "no halt was set")
    elif args.cmd == "suppress":
        journal.suppress(db, f"handle:{args.handle.lower().lstrip('@')}", args.reason, "manual", now)
    elif args.cmd == "release":
        with journal.tx(db):
            db.execute("UPDATE holds SET released_at=? WHERE campaign=? AND page_id=? AND step=? "
                       "AND released_at IS NULL", (journal.iso(now), args.campaign, norm_page(args.page_id), args.step))
    elif args.cmd == "resolve-send":
        fields = {"status": "resolved_not_sent"} if args.outcome == "not_sent" else {
            "status": "verified", "message_id": args.message_id, "note": "resolved as sent by a person"}
        if args.outcome == "sent" and not args.message_id:
            parser.error("--message-id is required to resolve as sent")
        journal.update(db, args.send_id, now, **fields)
        if args.outcome == "sent":
            Runner(config, db, Notion(), live=write).apply_notion(args.send_id)
    elif args.cmd == "resolve-legacy":
        print(history.resolve_sent(db, args.campaign, args.value, args.step, args.sent_at, args.note), "row(s)")
    elif args.cmd == "import-history":
        print(json.dumps(history.import_logs(db, Path(config["paths"]["legacy_logs"]), now), indent=2))
    elif args.cmd == "snapshot":
        print(history.snapshot_notion(db, Notion(), config, now), "Notion pages")
        print(json.dumps(history.classify(db), indent=2))
    elif args.cmd == "reconcile":
        print(Runner(config, db, Notion(), instagram(), live=write).reconcile(), "send(s) verified",
              "" if write else "(journal only; Notion is updated by the next live tick or --write)")
    else:
        journal.recover(db, now)
        net_cfg = config.get("network", {})
        network = netcheck.Network(net_cfg.get("egress_check_url", ""), net_cfg.get("blocked_egress", ()))
        runner = Runner(config, db, Notion(), instagram() if live else None, live=live, online=network)
        stopping = []
        signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))  # finish the step, then exit
        offline_streak, last_reconcile = 0, 0.0

        def reconcile(why):
            nonlocal last_reconcile
            last_reconcile = time.monotonic()
            try:
                print(runner.reconcile(), f"uncertain send(s) verified by reconcile ({why})", flush=True)
            except (Exception, Halted) as error:  # halted or offline: the ticks below handle it
                print(f"reconcile skipped: {type(error).__name__}: {error}", flush=True)
            finally:
                if runner.ig is not None:
                    runner.ig.close()
        if live:
            reconcile("start")
        while not stopping:
            if offline_streak and runner.online():
                print(f"network back after {offline_streak} offline check(s)", flush=True)
                offline_streak = 0
                journal.meta(db, "transient_streak", "0")
                if live:
                    reconcile("reconnect")  # before any new send; reconcile never resends
            if offline_streak:
                result = "offline"  # still offline: no Notion or Instagram calls this round
            else:
                try:
                    result = runner.tick()
                except Halted as why:
                    result = str(why)
                except Exception as error:  # e.g. Notion outage: never leave a row looking in-flight
                    journal.recover(db, datetime.now(timezone.utc))
                    result = "offline" if not runner.online() else f"error: {type(error).__name__}: {error}"
                if runner.ig is not None:
                    runner.ig.close()  # the browser only runs while a tick needs it
            if result == "offline":
                offline_streak += 1
            elif live and time.monotonic() - last_reconcile > 3600 and journal.open_uncertain(db):
                reconcile("hourly")
            stamp = datetime.now(timezone.utc)
            print(stamp.isoformat(timespec="seconds"), result, flush=True)
            if args.cmd == "tick":
                break
            pause = (netcheck.backoff_seconds(offline_streak) if offline_streak
                     else 60 if result in ("sent", "busy") else 300)
            journal.heartbeat(data, stamp, "offline" if offline_streak else "online", pause, network.ip)
            for _ in range(int(pause)):  # wake promptly on SIGTERM
                if stopping:
                    break
                time.sleep(1)
        if stopping:
            print("stopped cleanly between ticks", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

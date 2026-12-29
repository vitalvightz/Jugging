"use client";
import { DiscoveryHint } from "@/components/once-hint";

import Link from "next/link";
import Image from "next/image";
import {
  useCallback,
  useEffect,
  useEffectEvent,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { RequireAuth } from "@/components/auth-guard";
import { ManualExerciseLogger } from "@/components/manual-exercise-logger";
import { AssignedProgress, CoachPlans } from "./coach-plans";
import { CoachFeedback, LatestCoachFeedback, type FeedbackTarget } from "./coach-feedback";
import { CoachFighterContact } from "./coach-fighter-contact";
import { FighterMediaPanel } from "./fighter-media";
import { LogTraining } from "@/components/log-training";
import { useAppSession } from "@/components/auth-provider";
import {
  SessionDetails,
  TrainingBlock,
  SessionRow,
  type SessionDetailsCache,
} from "@/components/session-details";
import { Skeleton } from "@/components/skeleton";
import { WeightTrendChart } from "@/components/weight-trend-chart";
import {
  getFighterHistory,
  getFighterPlan,
  getFighterSessionDetails,
  getFighterInjuryRehab,
  getFighterWeight,
  type getSessionDetails,
} from "@/lib/api";
import type { CoachFighterInjuryRehab, CoachFighterWeight, CoachPlannedSession } from "@/lib/api-schema.generated";
import { InjuryDetails } from "@/components/today/injury-details";
import { InjuryChevron } from "@/components/today/injury-detail-sheet";
import { injuryClearanceLabel } from "@/components/today/injury-care-status";
import { RehabStageMeter, rehabStageLabel } from "@/components/today/rehab-progress-status";
import { InjuryTypeIcon, displayedInjuryType } from "@/components/today/injury-type-icon";
import { RegionThumbnail } from "@/components/body-map";
import { injuryImpactRiseText } from "@/lib/injury-impact";
import { isSafeAvatarImageUrl } from "@/lib/avatar-image-url";
import {
  coachRpc,
  coachConcerns,
  compareConcernsForMode,
  concernsForMode,
  checkInAlerts,
  coachCutStatus,
  groupCoachCheckIns,
  coachCheckInValues,
  coachRecoveryTone,
  completed,
  coachInviteShare,
  connectionSharing,
  formatList,
  dayOffset,
  fighterSummary,
  humanize,
  weekStart,
  type Connection,
  type Fighter,
} from "@/lib/coach";
import { chatLink, fetchInbox, inboxTime, type InboxRow } from "@/lib/coach-chat";
import { CALENDAR_WEEKDAYS } from "@/lib/plan-calendar";
import { formatAppDate } from "@/lib/date-format";
import {
  formatFastedState,
  formatWeight,
  formatWeightDelta,
  getBodyweightEntriesWithIndex,
  getBodyweightTrend,
  getDefaultBodyweightRange,
  getRangeStart,
  getTargetGap,
  type BodyweightRange,
} from "@/lib/nutrition-bodyweight";
import {
  sortTrainingHistory,
  type TrainingHistorySession,
} from "@/lib/training-history";
import { planRelevance, rosterPhysicalCompleted, useCoachMode, type CoachMode } from "@/lib/coach-mode";
import styles from "./coach-workspace.module.css";
import summary from "./training-summary.module.css";
import weightStyles from "./weight-tracker.module.css";

export function CoachWorkspace({
  fighterId,
  connectionsOnly = false,
  view = "overview",
}: {
  fighterId?: string;
  connectionsOnly?: boolean;
  view?: "training-history" | "overview" | "fighters" | "plans" | "log";
}) {
  const { session, me, isMeHydrated } = useAppSession();
  const coach = me?.profile.role === "coach" || me?.profile.role === "admin";
  const { coachMode, ready: coachModeReady } = useCoachMode(isMeHydrated && coach && session ? session.user_id : null);
  return (
    <RequireAuth>
      <div className={`${styles.workspace} ${view === "plans" ? styles.plansWorkspace : ""}`}>
        {!isMeHydrated || !session || !me || (coach && !coachModeReady) ? (
          <Loading tall={Boolean(fighterId)} />
        ) : connectionsOnly || !coach ? (
          <CoachAccess
            key={`${session.user_id}:${session.access_token}`}
            token={session.access_token}
            coach={coach}
          />
        ) : (
          <Fighters
            key={`${session.user_id}:${session.access_token}:${fighterId}`}
            token={session.access_token}
            fighterId={fighterId}
            view={view}
            coachMode={coachMode}
          />
        )}
      </div>
    </RequireAuth>
  );
}

// Reloads on focus and every 30 seconds, so access an athlete has ended drops
// off the screen. A failed load clears the data instead of leaving it stale.
function useLive<T>(fetcher: () => Promise<T>) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const latest = useRef(0);
  const reload = useCallback(async () => {
    const request = ++latest.current;
    try {
      const next = await fetcher();
      if (request !== latest.current) return;
      setData(next);
      setError("");
      return next;
    } catch (e) {
      if (request !== latest.current) return;
      setData(null);
      setError(e instanceof Error ? e.message : "Something went wrong.");
    }
  }, [fetcher]);
  useEffect(() => {
    const requests = latest;
    const onFocus = () => void reload();
    const first = window.setTimeout(onFocus, 0);
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void reload();
    }, 30_000);
    window.addEventListener("focus", onFocus);
    return () => {
      ++requests.current;
      window.clearTimeout(first);
      window.clearInterval(timer);
      window.removeEventListener("focus", onFocus);
    };
  }, [reload]);
  return { data, error, setError, reload };
}

function LoadState({
  error,
  loading,
  retry,
  tall = false,
}: {
  error: string;
  loading: boolean;
  /** A whole page is loading (not one panel): the footer waits for the page. */
  tall?: boolean;
  retry: () => void;
}) {
  return error ? (
    <div className={styles.error} role="alert">
      {error}
      <button className="ghost-button" type="button" onClick={retry}>
        Retry
      </button>
    </div>
  ) : loading ? (
    <Loading tall={tall} />
  ) : null;
}

function Loading({ tall = false }: { tall?: boolean }) {
  return (
    <div className={styles.loading} role="status" aria-label="Loading" data-page-loading={tall || undefined}>
      <Skeleton height={84} />
      <Skeleton height={148} />
      <Skeleton height={148} />
    </div>
  );
}

function CoachAccess({ token, coach }: { token: string; coach: boolean }) {
  const fetcher = useCallback(
    () => coachRpc<Connection[]>(token, "coach_connections_list"),
    [token],
  );
  const { data: connections, error, setError, reload } = useLive(fetcher);
  // The athlete's chats, for each connected coach's unread count and latest message.
  const [chats, setChats] = useState<InboxRow[] | null>(null);
  const connectedCoaches = (connections ?? []).filter(c => c.status === "accepted").map(c => c.coach_id).join(",");
  useEffect(() => {
    if (coach || !connectedCoaches) return;
    const controller = new AbortController();
    fetchInbox(token, controller.signal).then(setChats).catch(() => undefined);
    return () => controller.abort();
  }, [coach, token, connectedCoaches]);
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  async function command(action: string, id?: string, connection?: Connection) {
    if (busy) return;
    setBusy(true);
    // Accepting, or choosing to share the rest, shares training, weight,
    // recovery and injury status together. Nothing else grants health data.
    const share = action === "accept" || action === "consent";
    try {
      await coachRpc(token, "coach_connection_command", {
        p_action: ["logging", "media_on", "media_off"].includes(action) ? "consent" : action,
        p_id: id ?? null,
        p_email: action === "invite" ? email : null,
        p_recovery: share || connection?.share_recovery === true,
        p_injuries: share || connection?.share_injuries === true,
        p_weight: share || connection?.share_weight === true,
        p_logging: action === "accept" || action === "logging" || connection?.allow_session_logging === true,
        // Photos and voice notes are never shared by accepting; only by asking for it here.
        p_media: action === "media_on" || (action !== "media_off" && action !== "accept" && connection?.share_media === true),
      });
      if (action === "invite") setEmail("");
      await reload();
    } catch (e) {
      // A lost response may follow a committed acceptance. Read the saved state before asking for a retry.
      const current = action === "accept" ? await reload() : undefined;
      if (current?.some(row => row.id === id && row.status === "accepted")) return;
      setError(e instanceof Error ? e.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      {coach ? (
        <Link className={styles.back} href="/coach">
          ← Coach workspace
        </Link>
      ) : null}
      <h1>Coach access</h1>
      {coach ? (
        <form
          className={styles.invite}
          onSubmit={(event: FormEvent) => {
            event.preventDefault();
            void command("invite");
          }}
        >
          <input
            required
            type="email"
            maxLength={254}
            aria-label="Athlete email"
            placeholder="Athlete email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
          <button className="cta" disabled={busy}>
            Invite
          </button>
        </form>
      ) : null}
      <LoadState error={error} loading={!connections} retry={reload} />
      {connections?.length === 0 ? (
        <p className={styles.empty}>
          {coach
            ? "No invitations yet. After you invite, share the invite on WhatsApp so your athlete can accept."
            : "No coach invitations yet."}
        </p>
      ) : null}
      {/* Coach desktop: invitations sit two across instead of stretching. */}
      <div className={coach ? styles.connectionGrid : styles.connectionList}>
      {connections?.map((c) => {
        const pending = c.status === "pending";
        const name = c.coach_name || "Your coach";
        const sharing = connectionSharing(c);
        const chat = !coach && !pending ? chats?.find(row => row.other_id === c.coach_id) : undefined;
        const firstName = name.split(" ")[0];
        return (
          coach && pending ? <PendingInvite key={c.id} connection={c} busy={busy} onCancel={() => void command("remove", c.id)} /> :
          <article className={styles.connection} key={c.id}>
            <div className={styles.rowCopy}>
              <strong>{coach ? c.invited_email : name}</strong>
              <small>
                {coach
                  ? pending
                    ? "Pending"
                    : "Connected"
                  : pending
                    ? "Accepting shares training, weight, recovery and injuries, and lets your coach add sessions. Disconnect anytime."
                    : `Connected · ${sharing.label}`}
              </small>
              {!coach && !pending && sharing.note ? (
                <small>{sharing.note}</small>
              ) : null}
              {chat?.last_message_at ? (
                <p className={styles.chatPreview} data-unread={chat.unread ? true : undefined}>
                  {chat.last_from_me ? "You: " : `${firstName}: `}{chat.last_preview || "Message"}
                  <span> · {inboxTime(chat.last_message_at)}</span>
                </p>
              ) : null}
              {!coach && !pending && c.health_consent !== false ? (
                <small className={styles.mediaSharing}>
                  <span>{c.share_media ? "Sharing photos and voice notes" : "Not sharing photos and voice notes"}</span>
                  {c.share_media ? <button type="button" className={styles.inlineAction} disabled={busy}
                    onClick={() => void command("media_off", c.id, c)}>Stop</button> : null}
                </small>
              ) : null}
            </div>
            <div className={`${styles.actions} ${pending ? styles.invitationActions : ""}`}>
              {!coach && !pending ? (
                <Link className={`cta ${styles.messageCoach}`} href={chatLink("athlete", c.coach_id)}
                  aria-label={chat?.unread ? `Message ${name}, ${chat.unread} unread` : `Message ${name}`}>
                  <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round">
                    <path d="M4 5h16v11H9l-5 4z" />
                  </svg>
                  Message {firstName}
                  {chat?.unread ? <span className={styles.unreadBadge} aria-hidden="true">{chat.unread > 99 ? "99+" : chat.unread}</span> : null}
                </Link>
              ) : null}
              {!coach && !pending && sharing.missing.length ? (
                <button
                  className="ghost-button"
                  disabled={busy}
                  onClick={() => void command("consent", c.id, c)}
                >
                  Share {formatList(sharing.missing)}
                </button>
              ) : null}
              {!coach && !pending && !c.share_media && c.health_consent !== false ? (
                <button className="ghost-button" disabled={busy} onClick={() => void command("media_on", c.id, c)}>
                  Share photos &amp; voice notes
                </button>
              ) : null}
              {!coach && !pending && !c.allow_session_logging ? (
                <button className="ghost-button" disabled={busy} onClick={() => void command("logging", c.id, c)}>
                  Allow session logging
                </button>
              ) : null}
              {!coach && pending ? (
                <button
                  className="cta"
                  disabled={busy}
                  onClick={() => void command("accept", c.id)}
                >
                  Accept
                </button>
              ) : null}
              <button
                className="ghost-button"
                disabled={busy}
                onClick={() =>
                  void command(
                    coach ? "remove" : pending ? "decline" : "revoke",
                    c.id,
                  )
                }
              >
                {coach
                  ? pending
                    ? "Cancel"
                    : "Remove"
                  : pending
                    ? "Decline"
                    : "Disconnect"}
              </button>
            </div>
          </article>
        );
      })}
      </div>
    </>
  );
}

// A pending invite has one job: reach the athlete. Sharing leads, full width
// and thumb-height; copying is the fallback; cancelling sits apart in the
// header so it is never tapped by mistake while sharing.
function PendingInvite({ connection, busy, onCancel }: { connection: Connection; busy: boolean; onCancel: () => void }) {
  const [copied, setCopied] = useState<"" | "copied" | "failed">("");
  const share = coachInviteShare(connection, window.location.origin);
  return (
    <article className={`${styles.connection} ${styles.pendingInvite}`}>
      <div className={styles.inviteHeader}>
        <div className={styles.rowCopy}>
          <div className={styles.inviteTitle}><strong>{connection.invited_email}</strong><span className={styles.pendingBadge}>Pending</span></div>
          <small className={styles.inviteHint}>They sign in with this email to accept.</small>
        </div>
        <button type="button" className={styles.cancelInvite} disabled={busy} onClick={onCancel}
          aria-label={`Cancel invite to ${connection.invited_email}`}>
          Cancel
        </button>
      </div>
      <div className={styles.inviteActions}>
        <a className={styles.whatsappButton} href={share.whatsapp} target="_blank" rel="noopener noreferrer">
          <svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20"><path fill="currentColor" d="M12 2a10 10 0 0 0-8.6 15.1L2 22l5-1.3A10 10 0 1 0 12 2Zm0 18.2a8.2 8.2 0 0 1-4.2-1.2l-.3-.2-3 .8.8-2.9-.2-.3A8.2 8.2 0 1 1 12 20.2Zm4.5-6.1c-.2-.1-1.5-.7-1.7-.8-.2-.1-.4-.1-.6.1l-.8 1c-.1.2-.3.2-.5.1a6.7 6.7 0 0 1-3.3-2.9c-.2-.4.2-.4.7-1.3.1-.2 0-.3 0-.4l-.8-1.8c-.2-.5-.4-.4-.6-.4h-.5a1 1 0 0 0-.7.3 3 3 0 0 0-.9 2.2c0 1.3.9 2.5 1.1 2.7.1.2 1.8 2.8 4.4 3.9 1.6.7 2.3.8 3.1.6.5-.1 1.5-.6 1.7-1.2.2-.6.2-1.1.2-1.2-.1-.1-.2-.2-.4-.3Z"/></svg>
          Share on WhatsApp
        </a>
        <button
          type="button"
          className={`ghost-button ${styles.copyInvite}`}
          onClick={() => {
            navigator.clipboard.writeText(share.text).then(() => setCopied("copied"), () => setCopied("failed"));
          }}
        >
          {copied === "copied" ? "Copied ✓" : "Copy invite"}
        </button>
      </div>
      {copied === "failed" ? <small role="alert" className={styles.inviteError}>Copy failed. Share on WhatsApp instead.</small> : null}
    </article>
  );
}

function Fighters({ token, fighterId, view, coachMode }: { token: string; fighterId?: string; view: string; coachMode: CoachMode }) {
  const fetcher = useCallback(
    () =>
      coachRpc<Fighter[]>(token, "coach_fighters", {
        p_athlete_id: fighterId ?? null,
      }),
    [token, fighterId],
  );
  const { data: fighters, error, reload } = useLive(fetcher);
  const fighter = fighters?.[0];
  const loggingFighters = fighters?.filter((fighter) => fighter.allow_session_logging === true) ?? [];
  // Bumped when a session is logged, so the History list reads it at once.
  const [logged, setLogged] = useState(0);
  return (
    <>
      {view === "plans" ? null : <div className={styles.pageHead}>
        {fighterId ? (
          <Link className={styles.back} href={view === "training-history" ? "/coach/fighters" : "/coach"}>
            ← All fighters
          </Link>
        ) : (
          <h1>{view === "fighters" ? "Your fighters" : view === "plans" ? "Fighter Plans" : view === "log" ? "Log Session" : "Your corner. In focus."}</h1>
        )}
        {view !== "plans" && view !== "training-history" && loggingFighters.length ? (
          <LogTraining
            coachMode={coachMode}
            accessToken={token}
            autoOpen={view === "log"}
            variant="primary"
            fighters={loggingFighters.map((f) => ({
              id: f.id,
              name: f.name,
              today: f.today,
              sport: f.sport,
            }))}
            onSaved={() => {
              setLogged((count) => count + 1);
              void reload();
            }}
          />
        ) : null}
      </div>}
      {view === "plans" && fighters ? <CoachPlans key={token} token={token} fighters={fighters} coachMode={coachMode} /> : view === "log" && fighters && !loggingFighters.length ? <p className={styles.empty}>No fighters have authorised session logging.</p> : view === "log" && fighters ? <DiscoveryHint id="coach-log-consent" text="You can only log for fighters who said yes." /> : null}
      {fighterId && view !== "training-history" ? <h1 className={styles.srOnly}>Fighter overview</h1> : null}
      <LoadState error={error} loading={!fighters} retry={reload} tall={Boolean(fighterId)} />
      {!fighters ? null : !fighterId ? (
        view === "plans" || view === "log" ? null : <CoachDashboard token={token} fighters={fighters} rosterOnly={view === "fighters"} coachMode={coachMode} />
      ) : fighter && view === "training-history" ? (
        <TrainingHistory key={`${fighter.connection_id}:${fighter.plan_id}:${fighter.share_injuries}:${fighter.allow_session_logging}:${fighter.share_recovery}:${fighter.share_weight}:${fighter.today}`}
          token={token} athleteId={fighter.id} today={fighter.today}
          fightDate={fighter.fight_date} sport={fighter.sport} progressFighter={fighter} />
      ) : fighter ? (
        <FighterOverview
          fighter={fighter}
          token={token}
          historyKey={logged}
          coachMode={coachMode}
        />
      ) : (
        <section className={styles.panel}>
          <h2>Fighter unavailable</h2>
          <p className={styles.empty}>Not connected, or sharing has ended.</p>
        </section>
      )}
    </>
  );
}

function physicalWeek(fighter: Fighter, start = weekStart(fighter.today)) {
  const end = dayOffset(start, 6);
  const scheduled = fighter.schedule.filter(row => row.day >= start && row.day <= end && planRelevance(row.type) === "sc");
  const done = scheduled.filter(row => fighter.sessions.some(log =>
    log.session_id === row.id && log.plan_id === fighter.plan_id && log.day === row.day && completed(log)));
  return { done: done.length, scheduled: scheduled.length };
}

function physicalSummary(week: ReturnType<typeof physicalWeek>) {
  return week.scheduled ? `${week.done} of ${week.scheduled} scheduled sessions completed` : "No S&C sessions scheduled this week.";
}

function latestReport(fighter: Fighter, start = "") {
  return fighter.sparring_reports?.filter(row => row.day >= start && row.day <= fighter.today)
    .sort((a, b) => b.day.localeCompare(a.day))[0];
}

function reportSummary(report: NonNullable<Fighter["sparring_reports"]>[number]) {
  return `${formatAppDate(report.day)} · ${report.rounds} rounds · ${humanize(report.intensity)}`;
}

function RosterHighlight({ fighters, coachMode }: { fighters: Fighter[]; coachMode: CoachMode }) {
  if (coachMode === "technical") {
    const latest = fighters.flatMap(fighter => {
      const report = latestReport(fighter, weekStart(fighter.today));
      return report ? [{ fighter, report }] : [];
    }).sort((a, b) => b.report.day.localeCompare(a.report.day))[0];
    return <section className={styles.panel}><h2>Latest sparring this week</h2>
      {latest ? <p><Link href={`/coach/fighters/${latest.fighter.id}`}>{latest.fighter.name || "Fighter"}</Link> · {reportSummary(latest.report)}</p> : <p>No sparring report available this week.</p>}
    </section>;
  }
  return <RosterPhysicalWeek fighters={fighters} />;
}

function RosterPhysicalWeek({ fighters }: { fighters: Fighter[] }) {
  // The roster read has no schedules, so this counts completed work only; each
  // fighter's profile shows completed against scheduled.
  const total = rosterPhysicalCompleted(fighters);
  return <section className={styles.panel}><h2>Roster S&amp;C this week</h2>
    <p>{total ? `${total} S&C ${total === 1 ? "session" : "sessions"} completed` : "No S&C sessions completed this week."}</p>
    <small>Based on each fighter’s local training week.</small></section>;
}

function CoachDashboard({ token, fighters, rosterOnly = false, coachMode }: { token: string; fighters: Fighter[]; rosterOnly?: boolean; coachMode: CoachMode }) {
  const [query, setQuery] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  const [weights, setWeights] = useState<Record<string, { token: string; connectionId: string; weight: CoachFighterWeight | null; failed: boolean }>>({});
  useEffect(() => {
    let active = true;
    const eligible = fighters.filter(f => f.share_weight && (f.age == null || f.age >= 18));
    // Keep authorised results during the regular background refresh, but drop
    // anything belonging to an ended connection, changed account or consent.
    setWeights(previous => Object.fromEntries(eligible.flatMap(f => {
      const result = previous[f.id];
      return result?.token === token && result.connectionId === f.connection_id ? [[f.id, result]] : [];
    })));
    void Promise.all(eligible.map(async f => {
      const result = await getFighterWeight(token, f.id)
        .then(weight => ({ weight, failed: false }))
        .catch(() => ({ weight: null, failed: true }));
      return [f.id, { token, connectionId: f.connection_id, ...result }] as const;
    })).then(results => {
      if (active) setWeights(Object.fromEntries(results));
    });
    return () => { active = false; };
  }, [token, fighters]);
  const rows = fighters.map(fighter => {
    const eligible = fighter.share_weight && (fighter.age == null || fighter.age >= 18);
    const result = eligible && weights[fighter.id]?.token === token && weights[fighter.id]?.connectionId === fighter.connection_id ? weights[fighter.id] : undefined;
    return {
      fighter,
      summary: fighterSummary(fighter),
      concerns: concernsForMode(coachConcerns(fighter, result?.weight ?? null), coachMode),
      weightFailed: Boolean(result?.failed),
      cut: result?.weight ? coachCutStatus(result.weight, fighter.today) : null,
      weightPending: eligible && !result,
    };
  });
  const [calendarFor, setCalendarFor] = useState<string | null>(null);
  const pending = rows.some(row => row.weightPending);
  useEffect(() => {
    if (rosterOnly || pending) return;
    const position = window.history.state?.coachOverviewScroll;
    if (typeof position !== "number") return;
    const frame = window.requestAnimationFrame(() => {
      if (window.scrollY !== position) window.scrollTo({ top: position, behavior: "instant" });
      const state = { ...window.history.state };
      delete state.coachOverviewScroll;
      window.history.replaceState(state, "");
    });
    return () => window.cancelAnimationFrame(frame);
  }, [rosterOnly, pending]);
  const attention = rows.filter(row => row.concerns.length).sort((a, b) => compareConcernsForMode(coachMode)(a.concerns[0], b.concerns[0]));
  const upcoming = rows
    .filter(
      (row) =>
        row.summary.upcoming &&
        row.fighter.fight_date! <= dayOffset(row.fighter.today, 30),
    )
    .sort((a, b) => a.fighter.fight_date!.localeCompare(b.fighter.fight_date!));
  const visible = rows.filter(({ fighter }) =>
    `${fighter.name} ${fighter.sport ?? ""}`
      .toLowerCase()
      .includes(query.toLowerCase()),
  );
  const roster = (
    <section className={styles.panel}>
        <div className={styles.sectionHeading}>
          {rosterOnly ? (
            <span className={styles.muted}>
              {rows.length} {rows.length === 1 ? "fighter" : "fighters"}
            </span>
          ) : (
            <h2>Your fighters</h2>
          )}
          <div className={styles.actions}>
            {rows.length ? (
              <button
                type="button"
                className={styles.pill}
                aria-expanded={searchOpen}
                onClick={() => setSearchOpen(!searchOpen)}
              >
                Search
              </button>
            ) : null}
            <Link className={styles.pill} href="/coach/invitations">
              Invite
            </Link>
          </div>
        </div>
        {searchOpen ? (
          <input
            className={styles.search}
            type="search"
            aria-label="Search fighters"
            placeholder="Search name or sport"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        ) : null}
        {!visible.length ? (
          <p className={styles.empty}>
            {rows.length
              ? "No fighters match this search."
              : "Your corner starts here. Invite a fighter to get started."}
          </p>
        ) : (
          <ul className={styles.roster}>
            {visible.map(({ fighter: f, summary: s, concerns, cut, weightPending, weightFailed }) => (
              <FighterRow
                key={f.id}
                fighter={f}
                lead={<Avatar fighter={f} />}
                detail={[f.sport ? humanize(f.sport) : null, f.age != null ? `${f.age} years` : null, f.record, `${s.weekSessions} sessions`].filter(Boolean).join(" · ")}
                extra={[
                  f.last_training ? `Last trained ${formatAppDate(f.last_training.day)}` : null,
                  concerns[0]?.category === "weight" ? (s.recovery === "No concern reported" ? "Recovery normal" : `Recovery: ${s.recovery.toLowerCase()}`) : null,
                ].filter(Boolean).join(" · ") || undefined}
                below={rosterOnly ? <RosterProgress key={`${f.connection_id}:${f.plan_id}:${f.share_injuries}:${f.today}`} fighter={f} token={token} /> : null}
                end={
                  <span data-recovery-tone={concerns[0]?.tone} className={!concerns.length && !weightPending && s.recovery === "No concern reported" ? styles.positive : styles.muted}>
                    {concerns.length
                      ? concerns[0].category === "weight" ? cut?.label === "Unknown" ? "Weight unknown" : cut?.label ?? "Weight unavailable" : "Needs attention"
                      : weightPending ? "Checking weight…" : weightFailed ? "Weight unavailable" : s.recovery === "No concern reported" ? "Recovery normal" : s.recovery}
                  </span>
                }
              />
            ))}
          </ul>
        )}
      </section>
  );
  if (rosterOnly) return roster;
  if (pending) return <section className={styles.panel} role="status">
    <p>Checking roster alerts…</p>
    <Skeleton height={84} />
  </section>;
  const rosterLeads = !attention.length && !upcoming.length;
  return (
    <>
      {attention.length ? (
        <section className={`${styles.panel} ${styles.alertPanel}`} aria-label="Needs attention">
          <h2>Needs attention</h2>
          <ul className={styles.roster}>
            {attention.map(({ fighter: f, concerns }) => (
              <FighterRow
                key={f.id}
                fighter={f}
                section={concerns[0].section}
                extra={concerns.length > 1 ? `+${concerns.length - 1} more ${concerns.length === 2 ? "concern" : "concerns"}` : undefined}
                lead={<Avatar fighter={f} />}
                detail={<span data-recovery-tone={concerns[0].tone}>{concerns[0].reason}</span>}
              />
            ))}
          </ul>
        </section>
      ) : null}
      {upcoming.length ? (
        <section className={styles.panel}>
          <h2>Upcoming fights</h2>
          <ul className={styles.roster}>
            {upcoming.map(({ fighter: f }) => (
              <FighterRow
                key={f.id}
                fighter={f}
                lead={
                  <span className={styles.countdown}>
                    <strong>{daysUntil(f.today, f.fight_date!)}</strong>
                    <small>days</small>
                  </span>
                }
                detail={`${humanize(f.sport)} · ${formatAppDate(f.fight_date!)}`}
                action={
                  <button type="button" className={styles.pill} aria-expanded={calendarFor === f.id}
                    aria-label={`${calendarFor === f.id ? "Hide" : "Show"} ${f.name || "fighter"}'s calendar`}
                    onClick={() => setCalendarFor(calendarFor === f.id ? null : f.id)}>
                    {calendarFor === f.id ? "Hide calendar" : "Calendar"}
                  </button>
                }
                below={calendarFor === f.id ? (
                  <div className={styles.fightCalendar}>
                    {/* The fighter's own calendar: done, planned and fight day, under the same sharing rules. */}
                    <TrainingHistory
                      key={`fight-calendar:${f.id}:${f.connection_id}:${f.plan_id}:${f.today}`}
                      token={token} athleteId={f.id} today={f.today} fightDate={f.fight_date} sport={f.sport}
                    />
                  </div>
                ) : null}
              />
            ))}
          </ul>
        </section>
      ) : null}
      {rosterLeads ? roster : null}
      <section className={styles.metrics} aria-label="Roster summary">
        {(
          [
            ["Fighters", rows.length],
            ["Active this week", rows.filter((r) => r.summary.active).length],
            ["Needs attention", attention.length],
            ["Fights in 30 days", upcoming.length],
          ] as const
        ).map(([label, value]) => (
          <article className={styles.metric} key={label}>
            <span>{label}</span>
            <strong
              className={
                label === "Needs attention" && value
                  ? styles.concern
                  : undefined
              }
            >
              {label === "Needs attention" && pending ? "—" : value}
            </strong>
          </article>
        ))}
      </section>
      <RosterHighlight fighters={fighters} coachMode={coachMode} />
      {rosterLeads ? null : roster}
    </>
  );
}

function RosterProgress({ fighter, token }: { fighter: Fighter; token: string }) {
  const [expanded, setExpanded] = useState(false);
  return <div className={styles.fightCalendar}>
    <div className={styles.rosterActions}>
      {fighter.plan_id ? <button type="button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
        <small>Active plan</small><strong>{fighter.plan_name || "Current programme"}</strong><span>View weekly completion</span>
      </button> : <div><small>Active plan</small><strong>No active programme</strong></div>}
      <Link prefetch={false} href={`/coach/fighters/${fighter.id}?view=training-history`}>
        <strong>Training history</strong><span>View completed sessions</span>
      </Link>
    </div>
    {expanded && fighter.plan_id ? <RosterWeeklyProgress token={token} fighter={fighter} /> : null}
  </div>;
}

function RosterWeeklyProgress({ token, fighter }: { token: string; fighter: Fighter }) {
  const fetcher = useCallback(() => getFighterPlan(token, fighter.id, true), [token, fighter.id]);
  const { data, error, reload } = useLive(fetcher);
  return data ? <AssignedProgress planId={fighter.plan_id} fighter={fighter} schedule={data} />
    : <LoadState error={error} loading={!error} retry={reload} />;
}

function FighterRow({
  fighter: f,
  section,
  lead,
  detail,
  extra,
  end,
  action,
  below,
}: {
  fighter: Fighter;
  section?: string;
  lead: ReactNode;
  detail: ReactNode;
  extra?: ReactNode;
  end?: ReactNode;
  /** Sibling interactive action (e.g. Calendar toggle) placed beside the row link. */
  action?: ReactNode;
  /** Shown under the row, outside its link (e.g. an expandable calendar). */
  below?: ReactNode;
}) {
  const link = (
    <Link href={`/coach/fighters/${f.id}${section ? `#${section}` : ""}`} className={styles.rowLink}
      onNavigate={section ? () => {
        window.history.replaceState({ ...window.history.state, coachOverviewScroll: window.scrollY }, "");
      } : undefined}>
      {lead}
      <span className={styles.rowCopy}>
        <strong>{f.name || "Fighter"}</strong>
        {detail ? <small>{detail}</small> : null}
        {extra ? <small>{extra}</small> : null}
      </span>
      {end}
    </Link>
  );
  return (
    <li>
      {action ? (
        <div className={styles.rowWithAction}>
          {link}
          {action}
        </div>
      ) : link}
      {below}
    </li>
  );
}

function daysUntil(today: string, date: string) {
  return Math.max(
    0,
    Math.round((Date.parse(date) - Date.parse(today)) / 86400000),
  );
}

function Avatar({ fighter }: { fighter: Fighter }) {
  return isSafeAvatarImageUrl(fighter.avatar_url) ? (
    <Image
      unoptimized
      className={styles.avatar}
      src={fighter.avatar_url!}
      alt=""
      width={44}
      height={44}
    />
  ) : (
    <span className={styles.avatar} aria-hidden="true">
      {fighter.name
        .trim()
        .split(/\s+/)
        .map((p) => p[0])
        .slice(0, 2)
        .join("") || "F"}
    </span>
  );
}

/**
 * A fighter-profile section. Closed by default, with a one-line summary in its
 * header, so the profile reads as a short list on a phone; a coach opens what
 * they need. A warning leads its summary in words (not only colour) and the
 * line wraps rather than cut it off. Each section remembers being left open,
 * per fighter, on this device.
 */
function FoldableSection({ title, summary, tone, children, id, scope, autoOpen = false, lazy = false }: {
  title: string; summary?: ReactNode; tone?: string; id: string;
  /** Content, or content given whether the section has been opened yet. */
  children: ReactNode | ((shown: boolean) => ReactNode);
  /** Whose profile: a section opened for one fighter stays closed for the next. */
  scope: string;
  /** The one section the profile opens by itself (see profileFocus) until the coach chooses. */
  autoOpen?: boolean;
  /** Mount the content (and its requests) only once the section is first opened. */
  lazy?: boolean;
}) {
  const fold = useRef<HTMLDetailsElement>(null);
  const tapped = useRef(false);
  const [shown, setShown] = useState(false);
  const key = `coach-fold:${scope}:${id}`;
  // Before paint: the section is already open or closed when the page appears.
  useLayoutEffect(() => {
    const element = fold.current;
    if (!element) return;
    let chosen: string | null = null;
    try { chosen = window.localStorage.getItem(key); } catch { /* storage unavailable */ }
    element.open = chosen ? chosen === "open" : autoOpen;
    if (element.open) setShown(true);
  }, [key, autoOpen]);
  return <section id={id} className={`${styles.panel} ${styles.fold}`}><details ref={fold}
    onToggle={event => {
      if (event.currentTarget.open) setShown(true);
      // Only the coach's own tap is remembered; automatic opening and
      // Needs-attention links are not a choice.
      if (!tapped.current) return;
      tapped.current = false;
      try { window.localStorage.setItem(key, event.currentTarget.open ? "open" : "closed"); } catch { /* storage unavailable */ }
    }}>
    <summary className={styles.foldTitle} onClick={() => { tapped.current = true; }}>
      <span className={styles.foldHeading}><h2>{title}</h2>
        {summary ? <small className={styles.foldSummary} data-recovery-tone={tone}>{summary}</small> : null}</span>
      <span aria-hidden="true">⌄</span>
    </summary>
    <div className={styles.foldContent}>
      {typeof children === "function" ? children(shown) : lazy && !shown ? null : children}
    </div>
  </details></section>;
}

const plural = (count: number, one: string, many = `${one}s`) => `${count} ${count === 1 ? one : many}`;

// Which section a profile opens by itself: the first, in the coaching mode's
// order, that has something to show.
const PROFILE_FOCUS: Record<CoachMode, string[]> = {
  technical: ["sparring", "training-history", "recovery", "weekly"],
  sc: ["weekly", "fight-weight", "recovery", "training-history"],
};
function profileFocus(mode: CoachMode, hasData: Record<string, boolean>): string | null {
  return PROFILE_FOCUS[mode].find(id => hasData[id]) ?? null;
}

function FighterOverview({
  fighter: f,
  token,
  historyKey,
  coachMode,
}: {
  fighter: Fighter;
  token: string;
  historyKey: number;
  coachMode: CoachMode;
}) {
  const summary = fighterSummary(f);
  const [weightResult, setWeightResult] = useState<{ key: string; weight: CoachFighterWeight | null; failed: boolean } | null>(null);
  const weightKey = `${f.id}:${f.share_weight}:${token}`;
  const weight = weightResult?.key === weightKey && f.share_weight ? weightResult.weight : null;
  const weightFailed = weightResult?.key === weightKey && weightResult.failed;
  useEffect(() => {
    if (!f.share_weight) { setWeightResult(null); return; }
    let active = true;
    getFighterWeight(token, f.id).then(weight => { if (active) setWeightResult({ key: weightKey, weight, failed: false }); })
      .catch(() => { if (active) setWeightResult({ key: weightKey, weight: null, failed: true }); });
    return () => { active = false; };
  }, [token, f, weightKey]);
  const injuryCount = f.share_injuries ? f.injuries?.length ?? 0 : 0;
  const rehabKey = `${f.connection_id}:${f.id}:${injuryCount}:${token}`;
  const [selectedInjury, setSelectedInjury] = useState<string | null>(null);
  const [rehabResult, setRehabResult] = useState<{ key: string; rehab: CoachFighterInjuryRehab } | null>(null);
  useEffect(() => {
    if (!injuryCount) return;
    let active = true;
    // Stages are extra detail: a failed read leaves the injury list as it was.
    getFighterInjuryRehab(token, f.id).then(rehab => { if (active) setRehabResult({ key: rehabKey, rehab }); })
      .catch(() => { if (active) setRehabResult(null); });
    return () => { active = false; };
  }, [token, f, injuryCount, rehabKey]);
  const rehabStages = rehabResult?.key === rehabKey && rehabResult.rehab.shared ? rehabResult.rehab.injuries : [];
  const [allConcerns, setAllConcerns] = useState(false);
  const concerns = concernsForMode(coachConcerns(f, weight), coachMode);
  const sharingKey = `${f.share_weight}:${f.share_recovery}:${f.share_injuries}:${f.allow_session_logging}`;
  const [allSparring, setAllSparring] = useState(false);
  const [allCheckIns, setAllCheckIns] = useState(false);
  const [week, setWeek] = useState(weekStart(f.today));
  // The profile mounts after access and roster data resolve, so the router's
  // first attempt to scroll to a fragment can precede the section itself.
  const openLinkedSection = useEffectEvent(() => {
    const section = window.location.hash.slice(1);
    if (!section) return;
    const target = document.getElementById(section);
    const fold = target?.querySelector(":scope > details");
    if (!(fold instanceof HTMLDetailsElement) || !target) return;
    if (section === "recovery") setAllCheckIns(false);
    if (section === "sparring") {
      const report = f.sparring_reports?.find(row => `contact:${row.id}` === concerns.find(c => c.section === section)?.id);
      if (report) { setWeek(weekStart(report.day)); setAllSparring(true); }
    }
    fold.open = true;
    const frame = window.requestAnimationFrame(() => {
      target.scrollIntoView({ block: "start", behavior: "instant" });
      fold.querySelector("summary")?.focus({ preventScroll: true });
    });
    return () => window.cancelAnimationFrame(frame);
  });
  useEffect(() => openLinkedSection(), [f.id]);

  const end = dayOffset(week, 6);
  const weekly = f.sessions.filter((s) => s.day >= week && s.day <= end);
  const done = weekly.filter(completed);
  const physical = physicalWeek(f, week);
  const reports =
    f.sparring_reports?.filter((s) => s.day >= week && s.day <= end) ?? [];
  const rpe = done.flatMap((s) =>
    s.rpe !== null && s.rpe !== undefined ? [s.rpe] : [],
  );
  const minutes = done.reduce((total, s) => total + (s.duration ?? 0), 0);
  const campStart = f.schedule.map((s) => s.day).sort()[0];
  const campProgress =
    campStart && campStart <= f.today && f.fight_date && f.fight_date >= f.today && f.fight_date > campStart
      ? Math.max(
          0,
          Math.min(
            100,
            Math.round(
              ((Date.parse(f.today) - Date.parse(campStart)) /
                (Date.parse(f.fight_date) - Date.parse(campStart))) *
                100,
            ),
          ),
        )
      : null;
  const checkIns = groupCoachCheckIns(f.share_recovery ? (f.recovery ?? []).filter(row => row.day <= f.today) : []);
  const latest = checkIns[0];
  const latestSleep = latest?.readings.find(row => row.sleep != null || row.sleep_quality != null);
  const latestBody = latest?.readings.find(row => row.body != null || row.readiness != null);
  const recoveryRecent = Boolean(latest && latest.day >= dayOffset(f.today, -6));
  const sleepTone = !recoveryRecent ? "unknown" : coachRecoveryTone(latestSleep?.sleep ? "sleep" : "sleep_quality", latestSleep?.sleep ?? latestSleep?.sleep_quality);
  const bodyTone = !recoveryRecent ? "unknown" : coachRecoveryTone("readiness", latestBody?.body ?? latestBody?.readiness);
  const warnings = checkInAlerts(recoveryRecent ? latest?.readings ?? [] : []).map(label => ({ label, tone: "concern" as const }));
  const injuries = f.share_injuries ? f.injuries ?? [] : [];
  const injuryTone = injuries.some(injury => injury.severity === "severe") ? "concern" : injuries.some(injury => ["mild", "moderate"].includes(injury.severity)) ? "caution" : "unknown";
  const [feedbackRevision, setFeedbackRevision] = useState(0);
  const onFeedbackSaved = () => setFeedbackRevision(value => value + 1);
  // Review opens the existing record read-only path; it never adds an editor.
  const [review, setReview] = useState<HistoryReview | null>(null);
  const [reviewReport, setReviewReport] = useState<{ id: string; key: number } | null>(null);
  const [reviewMissing, setReviewMissing] = useState(false);
  const onReviewMissing = useCallback(() => setReviewMissing(true), []);
  const openFeedbackRecord = (target: FeedbackTarget) => {
    setReviewMissing(false);
    if (target.source === "sparring") {
      const report = f.sparring_reports?.find(row => row.id === target.target_id);
      if (!report) { setReviewMissing(true); return; }
      setWeek(weekStart(report.day));
      setAllSparring(true);
      setReviewReport(current => ({ id: report.id, key: (current?.key ?? 0) + 1 }));
    } else if (target.source === "unlxck" || target.source === "external") {
      setReview(current => ({ source: target.source as HistoryReview["source"], id: target.target_id, key: (current?.key ?? 0) + 1 }));
    } else setReviewMissing(true);
  };
  useEffect(() => {
    // A record review opens Training history (mounting it, as it loads on demand).
    if (!review) return;
    const fold = document.querySelector<HTMLDetailsElement>("#training-history details");
    if (fold && !fold.open) fold.open = true;
  }, [review]);
  useEffect(() => {
    // Runs once per review request, after the report's week has rendered.
    if (!reviewReport) return;
    const item = document.getElementById(`sparring-report-${reviewReport.id}`);
    const fold = item?.closest("details");
    if (fold) fold.open = true;
    item?.scrollIntoView({ block: "center" });
    item?.focus();
  }, [reviewReport]);
  const recentReport = latestReport(f);
  const readiness = f.share_recovery ? (f.recovery ?? []).filter(r => r.day <= f.today && r.readiness != null).sort((a, b) => b.day.localeCompare(a.day))[0] : undefined;
  const unknown = f.share_recovery ? "Not recorded" : "Not shared";
  // One line per section header: enough to decide whether to open it.
  const weekLabel = week === weekStart(f.today) ? "This week" : `Week of ${formatAppDate(week)}`;
  const weeklySummary = [weekLabel, plural(done.length, "session"), physical.scheduled ? `S&C ${physical.done}/${physical.scheduled}` : null]
    .filter(Boolean).join(" · ");
  // Intensity is per report, so "hard" counts sessions, never rounds.
  const hardSessions = reports.filter(report => report.intensity === "hard").length;
  const rocked = f.share_injuries && reports.some(report => report.rocked);
  const heavyContact = f.share_injuries && reports.some(report => report.head_contact === "heavy");
  const sparringSummary = reports.length
    ? [rocked ? "⚠ Rocked reported" : heavyContact ? "⚠ Heavy head contact" : null,
      plural(reports.length, "report"), plural(reports.reduce((sum, report) => sum + report.rounds, 0), "round"),
      hardSessions ? plural(hardSessions, "hard session") : null].filter(Boolean).join(" · ")
    : `No reports · ${weekLabel.toLowerCase()}`;
  const cut = f.share_weight ? coachCutStatus(weight, f.today) : null;
  const weightSummary = !f.share_weight ? "Not shared" : weightFailed ? "Unavailable" : !weight ? "Loading…"
    : !weight.shared ? "Not shared" : weight.current_weight_kg == null ? "No weight logged"
      : [cut && (cut.tone === "red" || cut.tone === "amber") ? `⚠ ${cut.label}` : null,
        formatWeight(weight.current_weight_kg), weight.target_weight_kg != null ? `target ${formatWeight(weight.target_weight_kg)}` : null,
        cut?.tone === "green" ? cut.label : null].filter(Boolean).join(" · ");
  const weightTone = cut?.tone === "red" ? "concern" : cut?.tone === "amber" ? "caution" : undefined;
  const lastDone = [...f.sessions].filter(session => completed(session) && session.day <= f.today).sort((a, b) => b.day.localeCompare(a.day))[0];
  const historySummary = f.last_training ? `Last · ${humanize(f.last_training.activity)} · ${formatAppDate(f.last_training.day)}`
    : lastDone ? `Last session · ${formatAppDate(lastDone.day)}` : "No training logged yet";
  const recoverySummary = [
    injuries.length ? `⚠ ${plural(injuries.length, "open injury", "open injuries")}` : null,
    f.share_recovery ? (warnings.length ? `${injuries.length ? "" : "⚠ "}${plural(warnings.length, "recovery concern")}` : latest ? `Check-in ${formatAppDate(latest.day)}` : "No check-ins")
      : "Check-ins not shared",
  ].filter(Boolean).join(" · ");
  const candidate = profileFocus(coachMode, {
    weekly: done.length > 0 || physical.scheduled > 0,
    sparring: reports.length > 0,
    // Still loading counts as data, so the choice doesn't jump past it and back.
    "fight-weight": f.share_weight && !weightFailed && (!weight || (weight.shared && weight.current_weight_kg != null)),
    "training-history": Boolean(f.last_training || lastDone),
    recovery: injuries.length > 0 || (f.share_recovery && checkIns.length > 0),
  });
  // Decided once per mode for this visit: data arriving or refreshing later
  // never moves the open section under the coach. Only switching mode re-decides.
  const [decided, setDecided] = useState<{ fighter: string; byMode: Partial<Record<CoachMode, string | null>> }>(
    () => ({ fighter: f.id, byMode: { [coachMode]: candidate } }));
  const known = decided.fighter === f.id && coachMode in decided.byMode;
  if (!known) setDecided({ fighter: f.id, byMode: { ...(decided.fighter === f.id ? decided.byMode : {}), [coachMode]: candidate } });
  const focus = known ? decided.byMode[coachMode] ?? null : candidate;
  // Filled in by the panels that load them.
  const [mediaSummary, setMediaSummary] = useState<string | null>(null);
  const [nudgeSummary, setNudgeSummary] = useState<string | null>(null);
  const recoveryTone = injuries.length ? injuryTone : warnings.length ? "caution" : undefined;
  return (
    <>
      <section className={styles.panel}>
        <div className={styles.identity}>
          <Avatar fighter={f} />
          <div className={styles.rowCopy}>
            <h2>{f.name || "Fighter"}</h2>
            {[f.sport ? humanize(f.sport) : null, f.age != null ? `${f.age} years` : null, f.record].filter(Boolean).length ?
              <small>{[f.sport ? humanize(f.sport) : null, f.age != null ? `${f.age} years` : null, f.record].filter(Boolean).join(" · ")}</small> : null}
            {[...new Set([...(f.technical_style ?? []), ...(f.tactical_style ?? []), f.stance].filter(value => value && value.trim().toLowerCase() !== f.sport?.trim().toLowerCase()))].length ?
              <small>{[...new Set([...(f.technical_style ?? []), ...(f.tactical_style ?? []), f.stance].filter(value => value && value.trim().toLowerCase() !== f.sport?.trim().toLowerCase()))].map(value => humanize(value)).join(" · ")}</small> : null}
            {f.last_training ? <small>Last training · {humanize(f.last_training.activity)} · {formatAppDate(f.last_training.day)}</small> : null}
            {summary.attention ? (
              <small className={styles.concern} data-recovery-tone={injuries.length ? injuryTone : undefined}>{summary.attention}</small>
            ) : null}
          </div>
          <Link className={styles.messageFighter} href={chatLink("coach", f.id)} aria-label={`Message ${f.name || "fighter"}`}>
            <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round"><path d="M4 5h16v11H9l-5 4z" /></svg>
            Message
          </Link>
        </div>
        <div className={styles.campGrid}>
          <div>
            <p className={styles.eyebrow}>Next fight</p>
            <p className={styles.bigNumber}>
              {summary.upcoming ? (
                <>
                  {daysUntil(f.today, f.fight_date!)}
                  <small>days</small>
                </>
              ) : (
                "—"
              )}
            </p>
            <small className={styles.muted}>
              {summary.upcoming
                ? formatAppDate(f.fight_date!)
                : "Not scheduled"}
            </small>
          </div>
          {campProgress !== null ? <div>
            <p className={styles.eyebrow}>Camp timeline</p>
            <strong>
              {campProgress !== null ? `${campProgress}% elapsed` : "—"}
            </strong>
            {campProgress !== null ? (
              <progress
                aria-label="Camp timeline elapsed"
                value={campProgress}
                max={100}
              />
            ) : null}
          </div> : null}
        </div>
      </section>
      <DiscoveryHint id="coach-fighter-sections" text="Tap a section to open it." />
      {/* Side by side on desktop, so the two short summaries don't each take a full row. */}
      <div className={styles.overviewPair}>
        {concerns.length ? <section className={`${styles.panel} ${styles.attentionPanel} ${styles.alertPanel}`} aria-label="Needs attention">
          <h2>Needs attention</h2>
          <ul>{(allConcerns ? concerns : concerns.slice(0, 3)).map(concern => <li key={concern.id} data-recovery-tone={concern.tone}>
            <a href={`#${concern.section}`} onClick={() => {
              if (concern.section === "sparring") {
                const report = f.sparring_reports?.find(report => `contact:${report.id}` === concern.id);
                if (report) { setWeek(weekStart(report.day)); setAllSparring(true); }
              }
              if (concern.section === "recovery") setAllCheckIns(false);
              const target = document.getElementById(concern.section);
              const details = target?.querySelector("details");
              if (details) details.open = true;
            }}><span>{concern.reason}</span><span aria-hidden="true">›</span></a>
          </li>)}</ul>
          {concerns.length > 3 ? <button type="button" className="ghost-button" aria-expanded={allConcerns} onClick={() => setAllConcerns(!allConcerns)}>{allConcerns ? "Show fewer" : "View all"}</button> : null}
        </section> : null}
        <section className={styles.panel} aria-label="Coaching highlight">
          {coachMode === "technical" ? <>
            <h2>Latest sparring report</h2>
            <p>{recentReport ? reportSummary(recentReport) : "No sparring report available"}</p>
            <h2>Latest coach feedback</h2>
            {f.can_leave_feedback === false ? <p>No feedback available to you</p> :
              <LatestCoachFeedback key={`${f.connection_id}:${feedbackRevision}`} token={token} athleteId={f.id} onReview={openFeedbackRecord} />}
            {reviewMissing ? <p role="status">That record is no longer available.</p> : null}
          </> : <>
            <h2>This fighter’s S&amp;C this week</h2>
            <p>{physicalSummary(physicalWeek(f))}</p>
            {f.share_recovery && <p>{readiness ? `Readiness · ${readiness.readiness}/5 · ${formatAppDate(readiness.day)}${readiness.day < dayOffset(f.today, -6) ? " · Older check-in" : ""}` : "No readiness recorded"}</p>}
          </>}
        </section>
      </div>
      <FoldableSection scope={f.id} id="weekly" autoOpen={focus === "weekly"} title="Weekly performance" summary={weeklySummary}><section aria-label="Weekly performance">
        <DiscoveryHint id="coach-week-arrows" text="Use Previous and Next to see other weeks." />
        <div className={styles.sectionHeading}>
          <h2>Weekly performance</h2>
          <div className={styles.weekControls}>
            <button
              type="button"
              className={styles.pill}
              aria-label="Previous week"
              disabled={week <= weekStart(dayOffset(f.today, -49))}
              onClick={() => { setWeek(dayOffset(week, -7)); setAllSparring(false); }}
            >
              Previous
            </button>
            <span>
              {week === weekStart(f.today) ? "This week" : formatAppDate(week)}
            </span>
            <button
              type="button"
              className={styles.pill}
              aria-label="Next week"
              disabled={week >= weekStart(f.today)}
              onClick={() => { setWeek(dayOffset(week, 7)); setAllSparring(false); }}
            >
              Next
            </button>
          </div>
        </div>
        <div className={styles.metrics}>
          {[
            ["Sessions", done.length],
            [
              "Average RPE",
              rpe.length
                ? (rpe.reduce((a, b) => a + b, 0) / rpe.length).toFixed(1)
                : "—",
            ],
            [
              "S&C completed",
              physical.scheduled ? `${physical.done}/${physical.scheduled}` : "—",
            ],
            ["Minutes", minutes || "—"],
          ].map(([label, value]) => (
            <article className={styles.metric} key={label}>
              <span>{label}</span>
              <strong>{value}</strong>
            </article>
          ))}
        </div>
      </section>
      </FoldableSection>
      <FoldableSection scope={f.id} id="sparring" autoOpen={focus === "sparring"} title="Sparring" summary={sparringSummary} tone={rocked || heavyContact ? "concern" : undefined}>{reports.length ? (
        <section className={styles.panel}>
          <div className={styles.sectionHeading}>
            <h2>Sparring</h2>
            <span className={styles.muted}>
              {reports.length} {reports.length === 1 ? "report" : "reports"}
            </span>
          </div>
          <p className={styles.muted}>Recent sparring activity</p>
          <div className={styles.sparringStats}>
            <div><strong>{reports.reduce((sum, report) => sum + report.rounds, 0)}</strong><small>Rounds</small></div>
            <div><strong>{reports.length}</strong><small>Reports</small></div>
            <div><strong>{reports.filter(report => report.intensity === "hard").length}</strong><small>Hard</small></div>
          </div>
          <ul className={styles.sparringReports}>
            {[...reports].sort((a, b) => b.day.localeCompare(a.day)).slice(0, allSparring ? undefined : 3).map((s) => (
              <li key={s.id} id={`sparring-report-${s.id}`} tabIndex={-1}>
                <div className={styles.sectionHeading}><strong>{formatAppDate(s.day)}</strong>
                  <span className={styles.intensity} data-intensity={s.intensity}>{s.intensity === "medium" ? "Moderate" : humanize(s.intensity)}</span></div>
                <p>{s.rounds} rounds{f.share_injuries && s.head_contact != null ? ` · ${s.head_contact === "none" ? "No head contact" : `${humanize(s.head_contact)} head contact`}` : ""}</p>
                {f.share_injuries && s.rocked ? <p className={styles.rocked} role="note">⚠ Athlete reported being rocked</p> : null}
                <CoachFeedback onSaved={onFeedbackSaved} key={`${sharingKey}:${s.id}`} token={token} athleteId={f.id} source="sparring" targetId={s.id} editable={f.can_leave_feedback === true} />
              </li>
            ))}
          </ul>
          {reports.length > 3 ? <button type="button" className="ghost-button" aria-expanded={allSparring} onClick={() => setAllSparring(!allSparring)}>{allSparring ? "Show recent reports" : "View all reports"}</button> : null}
        </section>
      ) : (
        <section className={styles.panel}>
          <h2>Sparring</h2>
          <p className={styles.empty}>No sparring reports this week</p>
        </section>
      )}
      </FoldableSection>
      {/* A new key when sharing changes drops everything these loaded
          (weigh-ins, session rows, cached session records, an open record
          sheet) and reloads it under the new permissions. */}
      <FoldableSection scope={f.id} id="fight-weight" autoOpen={focus === "fight-weight"} title="Fight weight" summary={weightSummary} tone={weightTone}><FightWeight key={`weight:${sharingKey}`} fighter={f} weight={weight} failed={Boolean(weightFailed)} /></FoldableSection>
      <FoldableSection scope={f.id} id="media" title="Photos and voice notes" summary={mediaSummary ?? undefined}>
        {(shown: boolean) => <FighterMediaPanel token={token} fighter={f} onSummary={setMediaSummary} showFiles={shown} />}</FoldableSection>
      <FoldableSection scope={f.id} id="training-history" lazy autoOpen={focus === "training-history"} title="Training history" summary={historySummary}><TrainingHistory onFeedbackSaved={onFeedbackSaved} review={review} onReviewMissing={onReviewMissing}
        key={`history:${sharingKey}:${historyKey}:${f.plan_id}:${f.today}`}
        token={token}
        athleteId={f.id}
        today={f.today}
        fightDate={f.fight_date}
        sport={f.sport}
      /></FoldableSection>
      <FoldableSection scope={f.id} id="recovery" autoOpen={focus === "recovery"} title="Recovery" summary={recoverySummary} tone={recoveryTone === "unknown" ? undefined : recoveryTone}><section className={styles.panel}>
        <div className={styles.sectionHeading}><h2>Recovery</h2>{latest ? <small className={styles.muted}>Latest check-in · {formatAppDate(latest.day)}</small> : null}</div>
        <div className={styles.recoveryTop}>
        {injuries.length ? <div className={styles.recoveryPriority}>
          <h3>Open injuries · {injuries.length}</h3>
          <ul className={`${styles.activity} ${styles.injuryList}`}>{injuries.map(injury => {
            const rehab = rehabStages.find(row => row.injury_id === injury.id);
            const decision = rehab ? {
              outcome: rehab.outcome ?? "", summary: rehab.summary ?? "", reason_codes: rehab.reason_codes ?? [],
              stage: rehab.stage ?? undefined, live_stages: rehab.live_stages, recent_log: rehab.recent_log,
              progression: rehab.progression ? {
                reason_codes: rehab.progression.reason_codes,
                entry_basis: rehab.progression.entry_basis ?? undefined,
                next_transition: rehab.progression.next_transition ?? undefined,
              } : undefined,
            } : null;
            const area = humanize(injury.body_area);
            const injuryType = rehab?.display_injury_type ? humanize(rehab.display_injury_type).toLowerCase() : null;
            const injuryLabel = injuryType && !area.toLowerCase().endsWith(` ${injuryType}`)
              ? `${area} ${injuryType}` : area;
            const typeIcon = rehab ? <InjuryTypeIcon type={displayedInjuryType({ display_injury_type: rehab.display_injury_type }, area, "")} /> : null;
            const restrictions = rehab?.restrictions;
            const status = `${humanize(injury.severity)} · ${humanize(injury.status)}`;
            return <li key={injury.id}>
            <button type="button" className={styles.injuryTrigger} aria-haspopup="dialog"
              onClick={() => setSelectedInjury(injury.id)}>
            <span className="today-injury-summary-icon" aria-hidden="true">
              <RegionThumbnail area={injury.body_area} location={rehab?.canonical_location} laterality={rehab?.side} />
              {typeIcon}
            </span>
            <span className={styles.injuryBody}>
              <span className={styles.injuryHead}>
                <strong>{injuryLabel}</strong>
                <span data-recovery-tone={coachRecoveryTone("injury", injury.severity)}>{status}</span>
              </span>
              {decision?.stage ? <span className={styles.injuryStage}><RehabStageMeter decision={decision} compact />
                <small>Rehab · {rehabStageLabel(decision, true)}</small></span> : null}
              {rehab?.impact_rise ? <small className={styles.injuryImpactRise} data-recovery-tone="caution">⚠ {injuryImpactRiseText(rehab.impact_rise)}</small> : null}
            </span>
            <InjuryChevron />
            </button>
            {selectedInjury === injury.id ? <InjuryDetails coach onClose={() => setSelectedInjury(null)}
              area={injury.body_area} location={rehab?.canonical_location} side={rehab?.side}
              lead={<>{typeIcon}{injuryLabel}</>} context={<p className="muted">{status}</p>} decision={decision}>
              {rehab ? <section className="today-injury-guidance" aria-label="Clearance and restrictions">
                <p><strong>Athlete-reported clearance</strong> · {injuryClearanceLabel(rehab.clearance_scopes ? { scopes: rehab.clearance_scopes } : null) ?? "No report available"}</p>
                {restrictions?.contact_limit === "none" ? <p>No contact</p> : null}
                {restrictions?.contact_limit === "controlled" ? <p>Controlled contact only</p> : null}
                {restrictions?.blocked_regions.length ? <p>Loading restrictions · {restrictions.blocked_regions.map(humanize).join(", ")}</p> : null}
                {restrictions?.blocked_tags.length ? <p>Restricted movements · {restrictions.blocked_tags.map(humanize).join(", ")}</p> : null}
              </section> : <p className="muted">Rehab details unavailable.</p>}
            </InjuryDetails> : null}
          </li>; })}</ul>
        </div> : !f.share_injuries ? <p className={styles.muted}>Injuries: Not shared</p> : null}
        <div className={styles.recoveryNow}>
        {f.share_recovery && warnings.length ? <div className={styles.recoveryPriority}>
          <strong>Recovery concerns</strong>
          {warnings.map(value => <p key={value.label} data-recovery-tone={value.tone}>{value.label}</p>)}
        </div> : f.share_recovery && sleepTone === "good" && bodyTone === "good" ? <p data-recovery-tone="good">Recovery check-in: No new concerns</p> : null}
        <div className={`${styles.tiles} ${styles.recoveryTiles}`}>
          <div><span>Sleep</span><strong data-recovery-tone={sleepTone}>{latest && !recoveryRecent ? "Unknown · Older check-in" : latestSleep?.sleep ? humanize(latestSleep.sleep) : latestSleep?.sleep_quality != null ? `${latestSleep.sleep_quality}/5` : unknown}</strong></div>
          <div><span>Readiness</span><strong data-recovery-tone={bodyTone}>{latest && !recoveryRecent ? "Unknown · Older check-in" : latestBody?.body ? humanize(latestBody.body) : latestBody?.readiness != null ? `${latestBody.readiness}/5` : unknown}</strong></div>
        </div>
        </div>
        </div>
        {f.share_recovery ? <>
          <h3>Recent check-ins</h3>
          {checkIns.length ? <CheckIns rows={allCheckIns ? checkIns : checkIns.slice(0, 4)} collapsed={!allCheckIns} /> : <p className={styles.empty}>No check-ins recorded.</p>}
          {checkIns.length > 3 ? <button type="button" className="ghost-button" aria-expanded={allCheckIns} onClick={() => setAllCheckIns(!allCheckIns)}>{allCheckIns ? "Show recent check-ins" : "View all check-ins"}</button> : null}
        </> : <p className={styles.muted}>Recovery check-ins: Not shared</p>}
      </section></FoldableSection>
      {/* A setting, not a daily task: last, closed, its state in the header. */}
      <FoldableSection scope={f.id} id="check-in-nudge" title="Check-in nudge" summary={nudgeSummary ?? undefined}>
        <CoachFighterContact token={token} athleteId={f.id} name={f.name} age={f.age}
          healthConsent={Boolean(f.can_leave_feedback)} embedded onSummary={setNudgeSummary} />
      </FoldableSection>
    </>
  );
}

function CheckIns({ rows, collapsed }: { rows: ReturnType<typeof groupCoachCheckIns>; collapsed?: boolean }) {
  return <ul className={styles.checkInList} data-collapsed={collapsed || undefined}>{rows.map(row => <li key={row.day}>
    <strong>{formatAppDate(row.day)}</strong>
    <span className={styles.checkInReadings}>{coachCheckInValues(row.readings).map(value => <span key={value.label} data-recovery-tone={value.tone}>{value.label}</span>)}</span>
  </li>)}</ul>;
}

function mergeHistory(before: TrainingHistorySession[], after: TrainingHistorySession[]) {
  return sortTrainingHistory([...new Map([...before, ...after].map(row => [`${row.source}:${row.id}`, row])).values()]);
}
function trainingTone(row: TrainingHistorySession) {
  if (row.status === "modified" || row.status === "skipped") return row.status;
  const category = row.training_category ?? row.activity ?? row.session_type;
  if (category === "sparring") return "sparring";
  if (["rehab", "recovery"].includes(category ?? "")) return "rehab";
  if (["strength", "strength_power", "conditioning"].includes(category ?? "")) return "strength";
  return "training";
}
const HISTORY_STEP = 10;

// The athlete's own History, read-only: the same rows and the same session
// record, read through the coach endpoints that check the connection.
type HistoryReview = { source: TrainingHistorySession["source"]; id: string; key: number };

function TrainingHistory({
  progressFighter,
  onFeedbackSaved,
  review,
  onReviewMissing,
  token,
  athleteId,
  today,
  fightDate,
  sport,
}: {
  onFeedbackSaved?: () => void;
  progressFighter?: Fighter;
  /** Opens one record once per request, paging history until it is found. */
  review?: HistoryReview | null;
  onReviewMissing?: () => void;
  fightDate: string | null;
  sport: string | null;
  today: string;
  token: string;
  athleteId: string;
}) {
  const [planned, setPlanned] = useState<CoachPlannedSession[]>();
  const [planError, setPlanError] = useState(false);
  const [openPlan, setOpenPlan] = useState<string | null>(null);
  const [openBlock, setOpenBlock] = useState<number | null>(null);
  const [view, setView] = useState<"calendar" | "list">("calendar");
  const [month, setMonth] = useState(today.slice(0, 7));
  const [day, setDay] = useState(today);
  const [rows, setRows] = useState<TrainingHistorySession[] | null>(null);
  const [next, setNext] = useState<string | null>(null);
  const [visible, setVisible] = useState(HISTORY_STEP);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [selected, setSelected] = useState<TrainingHistorySession | null>(null);
  const [cache] = useState<SessionDetailsCache>(() => new Map());
  const [editing, setEditing] = useState<TrainingHistorySession | null>(null);
  const load = useCallback<typeof getSessionDetails>(
    (accessToken, source, id) =>
      getFighterSessionDetails(accessToken, athleteId, source, id),
    [athleteId],
  );
  // A failed read can mean access ended: drop the rows, the open record and
  // cached records rather than leaving them on screen.
  const fail = useCallback(() => {
    setRows(null);
    setNext(null);
    setSelected(null);
    setEditing(null);
    cache.clear();
    setError(true);
  }, [cache]);
  useEffect(() => {
    let active = true;
    getFighterHistory(token, athleteId)
      .then((page) => {
        if (!active) return;
        setRows(mergeHistory([], page.sessions));
        setNext(page.next_before_day ?? null);
      })
      .catch(() => {
        if (active) fail();
      });
    return () => {
      active = false;
    };
  }, [token, athleteId, attempt, fail]);
  useEffect(() => {
    let active = true;
    setPlanned(undefined); setPlanError(false);
    getFighterPlan(token, athleteId, true).then(plan => { if (active) setPlanned(plan); })
      .catch(() => { if (active) { setPlanned(undefined); setPlanError(true); } });
    return () => { active = false; };
  }, [token, athleteId, attempt]);
  async function more() {
    if (rows && next && visible + HISTORY_STEP > recordedRows.length) {
      setBusy(true);
      try {
        const page = await getFighterHistory(token, athleteId, next);
        setRows(mergeHistory(rows, page.sessions));
        setNext(page.next_before_day ?? null);
      } catch {
        fail();
        return;
      } finally {
        setBusy(false);
      }
    }
    setVisible(visible + HISTORY_STEP);
  }
  // A history page ends on a whole training day. Fetch until the selected
  // month is covered, following the existing exclusive before-day cursor.
  useEffect(() => {
    setBusy(false);
    if (view !== "calendar" || !rows || !next || next <= `${month}-01`) return;
    let active = true;
    setBusy(true);
    getFighterHistory(token, athleteId, next).then(page => {
      if (!active) return;
      if (page.next_before_day && page.next_before_day >= next) throw Error("History cursor did not advance");
      setRows(current => mergeHistory(current ?? [], page.sessions));
      setNext(page.next_before_day ?? null);
    }).catch(() => { if (active) fail(); }).finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [view, month, rows, next, token, athleteId, fail]);
  const reviewed = useRef(0);
  useEffect(() => {
    if (!review || review.key === reviewed.current || !rows) return;
    const row = rows.find(item => item.source === review.source && item.id === review.id);
    if (row || !next) {
      reviewed.current = review.key;
      if (row) setSelected(row); else onReviewMissing?.();
      return;
    }
    let active = true;
    getFighterHistory(token, athleteId, next).then(page => {
      if (!active) return;
      if (page.next_before_day && page.next_before_day >= next) throw Error("History cursor did not advance");
      setRows(current => mergeHistory(current ?? [], page.sessions));
      setNext(page.next_before_day ?? null);
    }).catch(() => { if (active) fail(); });
    return () => { active = false; };
  }, [review, rows, next, token, athleteId, fail, onReviewMissing]);
  const recordedRows = (rows ?? []).filter(row => row.completion_origin !== "day_credit" && row.training_day <= today && !(row as TrainingHistorySession & { deleted_at?: unknown }).deleted_at);
  const occurrenceKey = (planId: string | null | undefined, date: string, sessionId: string | null | undefined) =>
    `${planId}:${date}:${sessionId}`;
  const loggedOccurrences = new Set(recordedRows.map(row => occurrenceKey(row.plan_id, row.training_day, row.session_id)));
  const unlogged = new Map<string, CoachPlannedSession>();
  for (const session of planned ?? []) {
    // Older pages may still contain the log for this prescription.
    if (next && session.day < next) continue;
    const key = occurrenceKey(session.plan_id, session.day, session.id);
    if (!loggedOccurrences.has(key)) unlogged.set(key, session);
  }
  const unloggedPlans = [...unlogged.values()];
  const dayPlans = unloggedPlans.filter(session => session.day === day);
  const shown = view === "list" ? recordedRows.slice(0, visible) : recordedRows.filter(row => row.training_day === day);
  const first = new Date(`${month}-01T12:00:00Z`);
  const offset = (first.getUTCDay() + 6) % 7;
  const count = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)).getUTCDate();
  function changeMonth(delta: number) {
    const nextMonth = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + delta, 1)).toISOString().slice(0, 7);
    setMonth(nextMonth); setDay(`${nextMonth}-01`);
  }
  const historyList = (
      <div className={styles.history}>
        {[...new Set(shown.map((row) => row.training_day))].map((day) => (
          <section
            className="history-day-group"
            key={day}
            aria-label={formatAppDate(day)}
          >
            {view === "list" ? <h3>{formatAppDate(day)}</h3> : null}
            <ul className="history-list">
              {shown
                .filter((row) => row.training_day === day)
                .map((row) => (
                  <SessionRow
                    key={`${row.source}-${row.id}`}
                    row={row}
                    onOpen={() => setSelected(row)}
                  />
                ))}
            </ul>
          </section>
        ))}
      </div>
  );
  return (
    <section className={styles.panel}>
      {progressFighter ? <>
        <h1>{progressFighter.name || "Fighter"} — Training history</h1>
        {progressFighter.plan_id && !planError ? <AssignedProgress planId={progressFighter.plan_id} fighter={progressFighter} schedule={planned} /> : null}
      </> : null}
      <div className={styles.sectionHeading}>{progressFighter ? null : <h2>Training history</h2>}
        <div className={styles.actions} aria-label="History view">{(["calendar", "list"] as const).map(mode => <button key={mode} type="button" className={styles.pill} aria-pressed={view === mode} onClick={() => setView(mode)}>{mode === "calendar" ? "Calendar" : "List"}</button>)}</div>
      </div>
      {view === "calendar" && rows && !error ? <div className={styles.calendarLayout}>
        {/* Desktop: the month on the left, the chosen day beside it. */}
        <div className={styles.calendarPane}>
        <div className={styles.sectionHeading}>
          <strong>{first.toLocaleDateString("en-GB", { month: "long", year: "numeric", timeZone: "UTC" })}</strong>
          <div className={styles.actions}><button type="button" className={styles.pill} aria-label="Previous month" onClick={() => changeMonth(-1)}>‹</button>
            <button type="button" className={styles.pill} onClick={() => { setMonth(today.slice(0, 7)); setDay(today); }}>Today</button>
            <button type="button" className={styles.pill} aria-label="Next month" onClick={() => changeMonth(1)}>›</button></div>
        </div>
        <DiscoveryHint id="coach-calendar-day" text="Tap a day to see what they did." />
        <div className={styles.trainingCalendar} role="group" aria-label="Training calendar">
          {CALENDAR_WEEKDAYS.map(label => <small key={label}>{label.slice(0, 1)}</small>)}
          {Array.from({ length: offset }, (_, index) => <span key={`gap-${index}`} />)}
          {Array.from({ length: count }, (_, index) => {
            const iso = `${month}-${String(index + 1).padStart(2, "0")}`;
            const sessions = recordedRows.filter(row => row.training_day === iso);
            const plans = unloggedPlans.filter(row => row.day === iso);
            const skipped = sessions.filter(row => row.status === "skipped").length;
            const planTone = iso < today ? "overdue" : "planned";
            const fight = iso === fightDate;
            return <button type="button" key={iso} aria-label={`${formatAppDate(iso)}: ${sessions.length - skipped} completed sessions${skipped ? `, ${skipped} skipped` : ""}${plans.length ? `, ${plans.length} ${planTone}` : ""}${fight ? ", Fight day" : ""}`} aria-pressed={day === iso} aria-current={iso === today ? "date" : undefined} onClick={() => setDay(iso)}>
              {index + 1}<span className={styles.calendarDots}>{sessions.map(row => <i key={`${row.source}:${row.id}`} data-training-tone={trainingTone(row)} aria-label={trainingTone(row)} />)}{plans.map(row => <i key={`plan:${row.id}`} data-training-tone={planTone} aria-label={humanize(planTone)} />)}{fight ? <b className={styles.fightMarker} aria-label="Fight day">◆</b> : null}</span>
            </button>;
          })}
        </div>
        <div className={styles.calendarLegend}>{["strength", "sparring", "rehab", "modified", "training", "planned", "skipped", "overdue"].map(tone => <span key={tone}><i data-training-tone={tone} />{humanize(tone)}</span>)}</div>
        <small className={styles.muted}>◆ Fight day</small>
        </div>
        <div className={styles.dayPane}>
        {planError ? <p role="status" className={styles.muted}>Training schedule unavailable.</p> : null}
        {busy ? <p role="status" className={styles.muted}>Loading earlier sessions…</p> : null}
        <h3>{formatAppDate(day)}</h3>
        {day === fightDate ? <div className={styles.plannedSession}><strong>◆ Fight day</strong><p>{[sport ? humanize(sport) : null, formatAppDate(fightDate)].filter(Boolean).join(" · ")}</p></div> : null}
        {dayPlans.map(session => <article key={`${session.plan_id}:${session.id}`} className={styles.plannedSession}>
          <button type="button" className={styles.plannedToggle} aria-expanded={openPlan === session.id} onClick={() => { setOpenPlan(openPlan === session.id ? null : session.id); setOpenBlock(null); }}><strong>{session.title}</strong><span>{day < today ? "Overdue · Unlogged" : "Planned"} ⌄</span></button>
          {openPlan === session.id ? session.blocks.length ? <ol>{session.blocks.map((block, index) => <TrainingBlock key={index} block={block} index={index} open={openBlock === index} onToggle={() => setOpenBlock(openBlock === index ? null : index)} compact numbered={false} viewer="coach" planned />)}</ol> : <p className={styles.muted}>Exercise details unavailable.</p> : null}
        </article>)}
        {!busy && !shown.length && !dayPlans.length && day !== fightDate ? <p className={styles.empty}>No sessions recorded or planned for this day.</p> : null}
        {historyList}
        </div>
      </div> : null}
      {error ? (
        <div className={styles.error} role="alert">
          Unable to load training history.
          <button
            className="ghost-button"
            type="button"
            onClick={() => {
              setError(false);
              setVisible(HISTORY_STEP);
              setAttempt(attempt + 1);
            }}
          >
            Retry
          </button>
        </div>
      ) : !rows ? (
        <Loading />
      ) : view === "list" && !recordedRows.length ? (
        <p className={styles.empty}>No sessions recorded yet.</p>
      ) : null}
      {view === "calendar" && rows && !error ? null : historyList}
      {view === "list" && rows && !error && (visible < recordedRows.length || next) ? (
        <button
          className={`ghost-button ${styles.showMore}`}
          type="button"
          disabled={busy}
          onClick={() => void more()}
        >
          {busy ? "Loading…" : "Show earlier sessions"}
        </button>
      ) : null}
      {editing ? createPortal(
        <ManualExerciseLogger key={`${athleteId}:${editing.id}`} token={token} session={editing} fighterId={athleteId}
          onClose={() => { setEditing(null); cache.clear(); setAttempt(value => value + 1); }} />,
        document.body,
      ) : null}
      {/* Outside the workspace so its styles never reach the record sheet. */}
      {selected
        ? createPortal(
            <SessionDetails onFeedbackSaved={onFeedbackSaved}
              key={`${selected.source}:${selected.id}`}
              row={selected}
              token={token}
              cache={cache}
              viewer="coach"
              onEditExercises={selected.coach_exercises_editable ? () => {
                setEditing(selected);
                setSelected(null);
              } : undefined}
              load={load}
              onDismiss={() => setSelected(null)}
            />,
            document.body,
          )
        : null}
    </section>
  );
}

const RANGES: { value: BodyweightRange; label: string }[] = [
  { value: "7D", label: "7 days" },
  { value: "30D", label: "30 days" },
  { value: "All", label: "All" },
];
const WEIGH_INS = 3;

// The athlete's own weigh-ins and target, shown as recorded. Progress only:
// nothing here suggests how to make weight.
function FightWeight({ fighter: f, weight, failed }: { fighter: Fighter; weight: CoachFighterWeight | null; failed: boolean }) {
  const [range, setRange] = useState<BodyweightRange | null>(null);
  const [picked, setPicked] = useState<number | null>(null);
  const [showAll, setShowAll] = useState(false);
  const cut = f.share_weight ? coachCutStatus(weight, f.today) : null;
  const entries = weight?.entries ?? [];
  const logged = getBodyweightEntriesWithIndex(entries).filter(
    (entry) => entry.date <= f.today,
  );
  const current = weight?.current_weight_kg ?? logged[0]?.weight_kg ?? null;
  const target = weight?.target_weight_kg ?? null;
  const gap = getTargetGap(current, target);
  const activeRange = range ?? getDefaultBodyweightRange(entries, f.today);
  const trend = getBodyweightTrend(entries, activeRange, f.today);
  const selectedIndex =
    picked !== null && picked < trend.length ? picked : trend.length - 1;
  const selected = trend[selectedIndex];
  const fightDays =
    f.fight_date && f.fight_date >= f.today
      ? daysUntil(f.today, f.fight_date)
      : null;
  return (
    <section className={styles.panel}>
      <div className={styles.sectionHeading}>
        <h2>Fight weight</h2>
        {logged[0] ? (
          <span className={styles.muted}>
            Last logged {formatAppDate(logged[0].date)}
          </span>
        ) : null}
      </div>
      {!f.share_weight ? <p className={styles.empty}>Not shared.</p> : failed ? (
        <p className={styles.empty}>Unable to load weight.</p>
      ) : !weight ? (
        <Loading />
      ) : !weight.shared ? (
        <p className={styles.empty}>Not shared.</p>
      ) : current === null && target === null ? (
        <p className={styles.empty}>No weight logged yet.</p>
      ) : (
        <>
          <div className={styles.weightSummary}>
          {cut ? <div className={styles.cutStatus} data-recovery-tone={cut.tone === "red" ? "concern" : cut.tone === "amber" ? "caution" : cut.tone === "green" ? "good" : "unknown"}>
            <small>Weight-cut safety</small><strong>{cut.label}</strong><p>{cut.detail}</p>{weight.current_weight_recorded_at ? <small>Weight recorded · {formatAppDate(weight.current_weight_recorded_at.slice(0, 10))}</small> : null}
          </div> : null}
          <div className={`${styles.tiles} ${styles.weightTiles}`}>
            {[
              ["Current", formatWeight(current)],
              ["Target", target === null ? "Not set" : formatWeight(target)],
              ...(gap === null
                ? []
                : [
                    [
                      gap === 0
                        ? "At target weight"
                        : gap > 0
                          ? "Above target"
                          : "Under target",
                      formatWeight(Math.abs(gap)),
                    ],
                  ]),
              ...(weight.rolling_7_day_average_weight != null
                ? [
                    [
                      "7-day average",
                      formatWeight(weight.rolling_7_day_average_weight),
                    ],
                  ]
                : []),
              ...(weight.weekly_pace_kg != null
                ? [["Per week", formatWeightDelta(weight.weekly_pace_kg)]]
                : []),
              ...(fightDays === null
                ? []
                : [["Days to fight", String(fightDays)]]),
            ].map(([label, value]) => (
              <div key={label}>
                <span>{label}</span>
                <strong>{value}</strong>
              </div>
            ))}
          </div>
          </div>
          {logged.length ? (
            <div className={`${weightStyles.trendCard} ${styles.compactWeight}`}>
              <div className={styles.sectionHeading}>
                <span className={styles.muted}>
                  {selected
                    ? `${formatWeight(selected.weight_kg)} · ${formatAppDate(selected.date)}`
                    : `No weights in the last ${activeRange === "7D" ? 7 : 30} days`}
                </span>
                <DiscoveryHint id="coach-weight-range" text="Pick a time range to see the change." />
                <div
                  className={`${summary.toggle} ${weightStyles.rangeToggle}`}
                  role="group"
                  aria-label="Weight range"
                >
                  {RANGES.map((item) => (
                    <button
                      key={item.value}
                      type="button"
                      aria-pressed={activeRange === item.value}
                      onClick={() => {
                        setRange(item.value);
                        setPicked(null);
                      }}
                    >
                      {item.label}
                    </button>
                  ))}
                </div>
              </div>
              {trend.length > 1 ? (
                <WeightTrendChart
                  trend={trend}
                  rangeStart={getRangeStart(activeRange, f.today)}
                  today={f.today}
                  targetKg={target}
                  selectedIndex={selectedIndex}
                  onSelect={setPicked}
                />
              ) : null}
            </div>
          ) : null}
          <ul className={styles.activity}>
            {(showAll ? logged : logged.slice(0, WEIGH_INS)).map(
              (entry, index) => {
                const previous = logged[index + 1];
                return (
                  <li key={entry.sourceIndex}>
                    <div>
                      <strong>{formatAppDate(entry.date)}</strong>
                      <small>
                        {[
                          entry.time,
                          entry.is_fasted == null
                            ? null
                            : formatFastedState(entry.is_fasted),
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </small>
                    </div>
                    <span>
                      <strong>{formatWeight(entry.weight_kg)}</strong>
                      {previous
                        ? ` ${formatWeightDelta(Math.round((entry.weight_kg - previous.weight_kg) * 10) / 10)}`
                        : ""}
                    </span>
                  </li>
                );
              },
            )}
          </ul>
          {logged.length > WEIGH_INS ? (
            <button
              className={`ghost-button ${styles.showMore}`}
              type="button"
              onClick={() => setShowAll(!showAll)}
            >
              {showAll ? "Show fewer" : `View all ${logged.length} weigh-ins`}
            </button>
          ) : null}
        </>
      )}
    </section>
  );
}

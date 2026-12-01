"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import type { FightIQPractice } from "@/lib/api-schema.generated";
import { getFightIQPractice } from "@/lib/api";
import {
  answeredToday, appendToday, athleteDay, improvementLine, lastSet, runSignature, SET_SIZE, setName, setProgress,
  shouldRest, summariseAreas, summaryOutcome, validAnswers, type DailyLog, type LastRun,
} from "@/lib/fight-iq-practice";
import { useAppSession } from "@/components/auth-provider";
import { LoadingCard } from "@/components/auth-guard";
import { FightIQArena, FightIQSummary } from "@/components/today/fight-iq-arena";
import styles from "@/components/today/daily-watch-preview.module.css";

const PRACTICE_KEY = "unlxck:fight-iq-practice:v1";

type Answers = Record<string, string>;
// Each question's latest result, kept across runs, so area accuracy reflects
// how the athlete reads that area now rather than their first attempt.
type Results = Record<string, boolean>;

function readJson<T>(key: string, valid: (value: unknown) => boolean, fallback: T): T {
  try {
    const value: unknown = JSON.parse(window.localStorage.getItem(key) ?? "null");
    return valid(value) ? value as T : fallback;
  } catch { return fallback; }
}

function writeJson(key: string, value: unknown) {
  try { window.localStorage.setItem(key, JSON.stringify(value)); } catch { /* in-memory only */ }
}

const isRecord = (value: unknown) => Boolean(value) && typeof value === "object" && !Array.isArray(value);
const isDailyLog = (value: unknown) => isRecord(value)
  && typeof (value as DailyLog).day === "string" && Array.isArray((value as DailyLog).keys);
const isLastRun = (value: unknown) => isRecord(value)
  && Number.isInteger((value as LastRun).correct) && Number.isInteger((value as LastRun).total);

const storageKeys = (athleteId: string) => ({
  answers: `${PRACTICE_KEY}:${athleteId}`,
  results: `${PRACTICE_KEY}:results:${athleteId}`,
  day: `${PRACTICE_KEY}:day:${athleteId}`,
  last: `${PRACTICE_KEY}:last:${athleteId}`,
});

const readLog = (athleteId: string) => readJson<DailyLog | null>(storageKeys(athleteId).day, isDailyLog, null);

/** Everything the screen shows, owned by the athlete it was loaded for. */
type Loaded = {
  owner: string;
  practice: FightIQPractice;
  answers: Answers;
  results: Results;
  index: number;
  resting: boolean;
};

/** Open Fight IQ practice: the athlete's whole rotation, served in daily sets
 * of five with accuracy by area. Kept on this device, like the Watch's answer. */
export function FightIQPracticeScreen() {
  const { session, me, isMeHydrated } = useAppSession();
  const token = session?.access_token;
  const athleteId = me?.profile.athlete_id;
  const timeZone = me?.profile.athlete_timezone;
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [failedFor, setFailedFor] = useState<string | null>(null);
  // A refreshed access token must not reload the practice (and move the athlete
  // off the result they are reading), so the load reads the token from a ref.
  const tokenRef = useRef(token);
  useEffect(() => { tokenRef.current = token; }, [token]);
  const hasToken = Boolean(token);

  useEffect(() => {
    const current = tokenRef.current;
    if (!current || !athleteId) return;
    const controller = new AbortController();
    getFightIQPractice(current, controller.signal).then(practice => {
      // A response for an athlete who has since signed out or switched is dropped.
      if (controller.signal.aborted) return;
      const ids = storageKeys(athleteId);
      const answers = validAnswers(readJson<Record<string, unknown>>(ids.answers, isRecord, {}), practice.questions);
      const next = practice.questions.findIndex(question => !(question.key in answers));
      setFailedFor(null);
      setLoaded({
        owner: athleteId,
        practice,
        answers,
        results: readJson<Results>(ids.results, isRecord, {}),
        index: next >= 0 ? next : practice.questions.length,
        // A set just finished and was not dismissed: open on its summary.
        resting: shouldRest(readLog(athleteId), athleteDay(timeZone)),
      });
    }).catch(() => { if (!controller.signal.aborted) setFailedFor(athleteId); });
    return () => controller.abort();
  }, [athleteId, hasToken, timeZone]);

  if (!isMeHydrated) return <LoadingCard label="Loading Fight IQ" />;

  if (athleteId && failedFor === athleteId) {
    return (
      <section className="panel today-shell today-empty-state">
        <div className="today-hero-copy"><h1>Fight IQ</h1><p className="muted">Couldn&apos;t load Fight IQ. Try again in a moment.</p></div>
      </section>
    );
  }

  // Never render (or act on) another athlete's practice after an account switch.
  if (!athleteId || !loaded || loaded.owner !== athleteId) return <LoadingCard label="Loading Fight IQ" />;

  const { practice, answers, results, index, resting } = loaded;
  const ids = storageKeys(athleteId);
  const day = athleteDay(timeZone);
  const todayKeys = answeredToday(readLog(athleteId), day);
  const total = practice.questions.length;
  const correct = practice.questions.filter(question => question.options.indexOf(answers[question.key] ?? "") === question.correct_index).length;
  const areas = summariseAreas(practice.questions, results);
  const update = (patch: Partial<Loaded>) => setLoaded({ ...loaded, ...patch });

  if (resting && index < total) {
    const finished = lastSet(todayKeys);
    const setCorrect = finished.filter(key => results[key]).length;
    return (
      <section className={`panel today-preview-screen ${styles.briefing} ${styles.arenaShell}`}>
        <FightIQSummary kicker={setName(todayKeys.length - finished.length)} heading={todayKeys.length <= SET_SIZE ? "Done for today" : "Bonus set done"}
          score={`${setCorrect} of ${finished.length} correct`} outcome={summaryOutcome(setCorrect, finished.length)}
          note="Come back tomorrow for a new set, or keep going now." {...areas}>
          <div className="today-action-row">
            <button type="button" className="cta" onClick={() => {
              // Remember the dismissal so a reload does not bring the summary back.
              const log = readJson<DailyLog | null>(ids.day, isDailyLog, null);
              if (log?.day === day) writeJson(ids.day, { ...log, seen: log.keys.length });
              update({ resting: false });
              window.scrollTo({ top: 0 });
            }}>Keep going</button>
            <Link href="/" className="secondary-button">Back to Home</Link>
          </div>
        </FightIQSummary>
      </section>
    );
  }

  if (index >= total) {
    const signature = runSignature(practice.scope, practice.questions.map(question => question.key));
    const improvement = improvementLine(correct, total, signature, readJson<LastRun | null>(ids.last, isLastRun, null));
    return (
      <section className={`panel today-preview-screen ${styles.briefing} ${styles.arenaShell}`}>
        <FightIQSummary kicker="Full run" heading={improvement ?? "Run complete"} score={`${correct} of ${total} correct`}
          outcome={summaryOutcome(correct, total)} note="Every miss you fix here is one less wrong call in a fight." {...areas}>
          <button type="button" className="cta" onClick={() => {
            writeJson(ids.last, { correct, total, signature });
            writeJson(ids.answers, {});
            update({ answers: {}, index: 0, resting: false });
            window.scrollTo({ top: 0 });
          }}>Run it back</button>
        </FightIQSummary>
      </section>
    );
  }

  const quiz = practice.questions[index];
  const selected = quiz.options.indexOf(answers[quiz.key] ?? "");
  const progress = setProgress(todayKeys, quiz.key);
  const last = index + 1 >= total;

  function answer(option: string) {
    if (quiz.key in answers) return false;
    const nextAnswers = { ...answers, [quiz.key]: option };
    const nextResults = { ...results, [quiz.key]: quiz.options.indexOf(option) === quiz.correct_index };
    writeJson(ids.answers, nextAnswers);
    writeJson(ids.results, nextResults);
    // Re-read the stored log so a page left open past midnight starts today fresh.
    writeJson(ids.day, appendToday(readJson<DailyLog | null>(ids.day, isDailyLog, null), athleteDay(timeZone), quiz.key));
    update({ answers: nextAnswers, results: nextResults });
    return true;
  }

  return (
    <section className={`panel today-preview-screen ${styles.briefing} ${styles.arenaShell}`}>
      <FightIQArena key={quiz.key} quiz={quiz} title={quiz.title} question={quiz.question}
        selected={selected} onAnswer={answer} label={`${progress.name} · ${progress.position} of ${SET_SIZE}`} />
      {practice.scope !== "style" && (
        <p className={styles.note}>Questions for your style are coming. Until then, these are from {practice.scope === "sport" ? "your sport" : "every sport"}.</p>
      )}
      {selected >= 0 && (
        <button type="button" className="cta" onClick={() => {
          update({ index: index + 1, resting: progress.complete && !last });
          window.scrollTo({ top: 0 });
        }}>{last ? "See results" : progress.complete ? "Finish set" : "Next"}</button>
      )}
    </section>
  );
}

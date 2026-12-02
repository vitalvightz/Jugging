"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import type { FightIQPractice } from "@/lib/api-schema.generated";
import { getFightIQPractice } from "@/lib/api";
import {
  answeredToday, appendToday, athleteDay, currentSetKeys, improvementLine, lastSet, newRunSeed, runSignature, SET_SIZE, setMarkers, setName,
  setProgress, shuffleForRun, setTakeaway, shouldRest, summariseAreas, summaryOutcome, validAnswers, type DailyLog, type LastRun,
} from "@/lib/fight-iq-practice";
import { useAppSession } from "@/components/auth-provider";
import { LoadingCard } from "@/components/auth-guard";
import { FightIQArena, FightIQSetResults, FightIQSummary } from "@/components/today/fight-iq-arena";
import { InjuryDetailSheet } from "@/components/today/injury-detail-sheet";
import { unlockFightIQAudio } from "@/lib/fight-iq-sound";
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
  seed: `${PRACTICE_KEY}:seed:${athleteId}`,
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

const TOP_ID = "fight-iq-top";

/** Full screen, like the Watch's Fight IQ: no app header or tab bar mid-set. */
function Immersive({ children }: { children: ReactNode }) {
  const router = useRouter();
  return (
    <InjuryDetailSheet title="Fight IQ" variant="screen" entrance="fade" closeLabel="Back to Home" panelClassName={styles.screen}
      onClose={() => router.push("/")}>
      <div id={TOP_ID} className={`today-preview-screen ${styles.briefing} ${styles.arenaShell}`}>{children}</div>
    </InjuryDetailSheet>
  );
}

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
    getFightIQPractice(current, controller.signal).then(served => {
      // A response for an athlete who has since signed out or switched is dropped.
      if (controller.signal.aborted) return;
      const ids = storageKeys(athleteId);
      // Each run has its own shuffled order, kept across reloads until the run ends.
      let seed = readJson<number | null>(ids.seed, Number.isInteger, null);
      if (seed === null) { seed = newRunSeed(); writeJson(ids.seed, seed); }
      const practice = { ...served, questions: shuffleForRun(served.questions, seed) };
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

  if (!isMeHydrated) return <Immersive><LoadingCard label="Loading Fight IQ" /></Immersive>;

  if (athleteId && failedFor === athleteId) {
    return (
      <Immersive>
        <div className="today-hero-copy"><h1>Fight IQ</h1><p className="muted">Couldn&apos;t load Fight IQ. Try again in a moment.</p></div>
      </Immersive>
    );
  }

  // Never render (or act on) another athlete's practice after an account switch.
  if (!athleteId || !loaded || loaded.owner !== athleteId) return <Immersive><LoadingCard label="Loading Fight IQ" /></Immersive>;

  const { practice, answers, results, index, resting } = loaded;
  const ids = storageKeys(athleteId);
  const day = athleteDay(timeZone);
  const todayKeys = answeredToday(readLog(athleteId), day);
  const total = practice.questions.length;
  const byKey = new Map(practice.questions.map(question => [question.key, question]));
  const correct = practice.questions.filter(question => question.options.indexOf(answers[question.key] ?? "") === question.correct_index).length;
  const areas = summariseAreas(practice.questions, results);
  const update = (patch: Partial<Loaded>) => {
    setLoaded({ ...loaded, ...patch });
    // The full screen scrolls itself, not the window.
    document.getElementById(TOP_ID)?.scrollIntoView({ block: "start" });
  };

  if (resting && index < total) {
    const finished = lastSet(todayKeys);
    const setCorrect = finished.filter(key => results[key]).length;
    const setQuestions = finished.flatMap(key => byKey.get(key) ?? []);
    return (
      <Immersive>
        <FightIQSetResults kicker={`${setName(todayKeys.length - finished.length)} complete`} correct={setCorrect} answered={finished.length}
          markers={setMarkers(finished, results)} takeaway={setTakeaway(setQuestions, results)} workOn={areas.workOn}>
          <div className="today-action-row">
            <button type="button" className="cta" onClick={() => {
              unlockFightIQAudio();
              // Remember the dismissal so a reload does not bring the results back.
              const log = readJson<DailyLog | null>(ids.day, isDailyLog, null);
              if (log?.day === day) writeJson(ids.day, { ...log, seen: log.keys.length });
              update({ resting: false });
            }}>{todayKeys.length <= SET_SIZE ? "Bonus set" : "Another set"}</button>
            <Link href="/" className="secondary-button">Done for today</Link>
          </div>
        </FightIQSetResults>
      </Immersive>
    );
  }

  if (index >= total) {
    // Sorted, so runs compare on the same questions whatever order they came in.
    const signature = runSignature(practice.scope, practice.questions.map(question => question.key).sort());
    const improvement = improvementLine(correct, total, signature, readJson<LastRun | null>(ids.last, isLastRun, null));
    return (
      <Immersive>
        <FightIQSummary kicker="Full run" heading={improvement ?? "Run complete"} score={`${correct} of ${total} correct`}
          outcome={summaryOutcome(correct, total)} note="Every miss you fix here is one less wrong call in a fight." {...areas}>
          <button type="button" className="cta" onClick={() => {
            unlockFightIQAudio();
            writeJson(ids.last, { correct, total, signature });
            writeJson(ids.answers, {});
            // A new run, a new order.
            const seed = newRunSeed();
            writeJson(ids.seed, seed);
            update({ practice: { ...practice, questions: shuffleForRun(practice.questions, seed) }, answers: {}, index: 0, resting: false });
          }}>Run it back</button>
        </FightIQSummary>
      </Immersive>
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
    setLoaded({ ...loaded!, answers: nextAnswers, results: nextResults });
    return true;
  }

  return (
    <Immersive>
      <FightIQArena key={quiz.key} quiz={quiz} title={quiz.title} question={quiz.question} selected={selected} onAnswer={answer}
        label={`${progress.name} · ${progress.position} of ${SET_SIZE}`} turn={progress.position - 1}
        markers={setMarkers(currentSetKeys(todayKeys, quiz.key), results)} />
      {practice.scope !== "style" && (
        <p className={styles.note}>Questions for your style are coming. Until then, these are from {practice.scope === "sport" ? "your sport" : "every sport"}.</p>
      )}
      {selected >= 0 && (
        <button type="button" className="cta" onClick={() => {
          unlockFightIQAudio();
          update({ index: index + 1, resting: progress.complete && !last });
        }}>
          {last ? "See results" : progress.complete ? "See your results" : "Next"}
        </button>
      )}
    </Immersive>
  );
}

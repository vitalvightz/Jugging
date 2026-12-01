"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import type { FightIQPractice } from "@/lib/api-schema.generated";
import { getFightIQPractice } from "@/lib/api";
import { answeredToday, lastSet, localDay, SET_SIZE, setName, setProgress, summariseAreas, type DailyLog } from "@/lib/fight-iq-practice";
import { useAppSession } from "@/components/auth-provider";
import { LoadingCard } from "@/components/auth-guard";
import { FightIQArena, FightIQSummary } from "@/components/today/fight-iq-arena";
import styles from "@/components/today/daily-watch-preview.module.css";

const PRACTICE_KEY = "unlxck:fight-iq-practice:v1";

type Answers = Record<string, string>;

function readAnswers(athleteId: string): Answers {
  try {
    const value = JSON.parse(window.localStorage.getItem(`${PRACTICE_KEY}:${athleteId}`) ?? "{}");
    return value && typeof value === "object" && !Array.isArray(value) ? value as Answers : {};
  } catch { return {}; }
}

type LastRun = { correct: number; total: number };

function readLastRun(athleteId: string): LastRun | null {
  try {
    const value = JSON.parse(window.localStorage.getItem(`${PRACTICE_KEY}:last:${athleteId}`) ?? "null");
    return value && Number.isInteger(value.correct) && Number.isInteger(value.total) ? value as LastRun : null;
  } catch { return null; }
}

function writeLastRun(athleteId: string, run: LastRun) {
  try { window.localStorage.setItem(`${PRACTICE_KEY}:last:${athleteId}`, JSON.stringify(run)); } catch { /* in-memory only */ }
}

/** Improvement over the previous full run, never a made-up score. */
function improvementLine(correct: number, total: number, last: LastRun | null): string | null {
  if (!last || last.total !== total) return null;
  const change = correct - last.correct;
  if (change > 0) return `Up ${change} on your last run.`;
  if (change < 0) return `${-change} fewer than your last run.`;
  return "Same as your last run.";
}

function writeAnswers(athleteId: string, answers: Answers) {
  try { window.localStorage.setItem(`${PRACTICE_KEY}:${athleteId}`, JSON.stringify(answers)); } catch { /* in-memory only */ }
}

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

/** Open Fight IQ practice: the athlete's whole rotation, served in daily sets
 * of five with accuracy by area. Kept on this device, like the Watch's answer. */
export function FightIQPracticeScreen() {
  const { session, me, isMeHydrated } = useAppSession();
  const token = session?.access_token;
  const athleteId = me?.profile.athlete_id;
  const [practice, setPractice] = useState<FightIQPractice | null>(null);
  const [failed, setFailed] = useState(false);
  const [answers, setAnswers] = useState<Answers>({});
  const [index, setIndex] = useState<number | null>(null);
  const [results, setResults] = useState<Results>({});
  const [todayKeys, setTodayKeys] = useState<string[]>([]);
  const [resting, setResting] = useState(false);

  useEffect(() => {
    if (!token || !athleteId) return;
    const controller = new AbortController();
    getFightIQPractice(token, controller.signal).then(value => {
      const saved = readAnswers(athleteId);
      const logged = answeredToday(readJson<DailyLog | null>(`${PRACTICE_KEY}:day:${athleteId}`, isDailyLog, null), localDay());
      setPractice(value);
      setAnswers(saved);
      setResults(readJson<Results>(`${PRACTICE_KEY}:results:${athleteId}`, isRecord, {}));
      setTodayKeys(logged);
      // A set just finished: open on its summary, with the option to keep going.
      setResting(logged.length > 0 && logged.length % SET_SIZE === 0);
      // Pick up at the first question not answered yet.
      const next = value.questions.findIndex(question => !(question.key in saved));
      setIndex(next >= 0 ? next : value.questions.length);
    }).catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [token, athleteId]);

  if (!isMeHydrated) return <LoadingCard label="Loading Fight IQ" />;

  if (failed) {
    return (
      <section className="panel today-shell today-empty-state">
        <div className="today-hero-copy"><h1>Fight IQ</h1><p className="muted">Couldn&apos;t load Fight IQ. Try again in a moment.</p></div>
      </section>
    );
  }

  if (!practice || index === null || !athleteId) return <LoadingCard label="Loading Fight IQ" />;

  const total = practice.questions.length;
  const answered = practice.questions.filter(question => question.key in answers);
  const correct = answered.filter(question => question.options.indexOf(answers[question.key]) === question.correct_index).length;
  const areas = summariseAreas(practice.questions, results);

  function startSet() {
    setResting(false);
    window.scrollTo({ top: 0 });
  }

  if (resting && index < total) {
    const finished = lastSet(todayKeys);
    const firstSet = todayKeys.length <= SET_SIZE;
    const setCorrect = finished.filter(key => results[key]).length;
    return (
      <section className={`panel today-preview-screen ${styles.briefing} ${styles.arenaShell}`}>
        <FightIQSummary kicker={setName(todayKeys.length - finished.length)} heading={firstSet ? "Done for today" : "Bonus set done"}
          score={`${setCorrect} of ${finished.length} correct`} note="Come back tomorrow for a new set, or keep going now." {...areas}>
          <div className="today-action-row">
            <button type="button" className="cta" onClick={startSet}>Keep going</button>
            <Link href="/" className="secondary-button">Back to Home</Link>
          </div>
        </FightIQSummary>
      </section>
    );
  }

  if (index >= total) {
    const improvement = improvementLine(correct, total, readLastRun(athleteId));
    return (
      <section className={`panel today-preview-screen ${styles.briefing} ${styles.arenaShell}`}>
        <FightIQSummary kicker="Full run" heading={improvement ?? "Run complete"} score={`${correct} of ${total} correct`}
          note="Every miss you fix here is one less wrong call in a fight." {...areas}>
        <button type="button" className="cta" onClick={() => {
          writeLastRun(athleteId, { correct, total });
          writeAnswers(athleteId, {});
          setAnswers({});
          setIndex(0);
          startSet();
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
    if (!athleteId || quiz.key in answers) return false;
    const next = { ...answers, [quiz.key]: option };
    const nextResults = { ...results, [quiz.key]: quiz.options.indexOf(option) === quiz.correct_index };
    writeAnswers(athleteId, next);
    writeJson(`${PRACTICE_KEY}:results:${athleteId}`, nextResults);
    const nextToday = [...todayKeys, quiz.key];
    writeJson(`${PRACTICE_KEY}:day:${athleteId}`, { day: localDay(), keys: nextToday });
    setAnswers(next);
    setResults(nextResults);
    setTodayKeys(nextToday);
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
          setIndex(index + 1);
          if (progress.complete && !last) setResting(true);
          window.scrollTo({ top: 0 });
        }}>{last ? "See results" : progress.complete ? "Finish set" : "Next"}</button>
      )}
    </section>
  );
}

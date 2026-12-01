"use client";

import { useEffect, useState } from "react";
import type { FightIQPractice } from "@/lib/api-schema.generated";
import { getFightIQPractice } from "@/lib/api";
import { useAppSession } from "@/components/auth-provider";
import { LoadingCard } from "@/components/auth-guard";
import { FightIQArena } from "@/components/today/fight-iq-arena";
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

/** Open Fight IQ practice: the whole question rotation, not one a day. */
export function FightIQPracticeScreen() {
  const { session, me, isMeHydrated } = useAppSession();
  const token = session?.access_token;
  const athleteId = me?.profile.athlete_id;
  const [practice, setPractice] = useState<FightIQPractice | null>(null);
  const [failed, setFailed] = useState(false);
  const [answers, setAnswers] = useState<Answers>({});
  const [index, setIndex] = useState<number | null>(null);

  useEffect(() => {
    if (!token || !athleteId) return;
    const controller = new AbortController();
    getFightIQPractice(token, controller.signal).then(value => {
      const saved = readAnswers(athleteId);
      setPractice(value);
      setAnswers(saved);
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

  if (index >= total) {
    const improvement = improvementLine(correct, total, readLastRun(athleteId));
    return (
      <section className={`panel today-preview-screen ${styles.briefing} ${styles.arenaShell}`}>
        <header>
          <p className="today-preview-meta">Fight IQ practice</p>
          <h1>{correct} of {total} correct</h1>
          {improvement && <p className={styles.mission}>{improvement}</p>}
          <p className={styles.insight}>Every miss you fix here is one less wrong call in a fight.</p>
        </header>
        <button type="button" className="cta" onClick={() => {
          writeLastRun(athleteId, { correct, total });
          writeAnswers(athleteId, {});
          setAnswers({});
          setIndex(0);
        }}>Run it back</button>
      </section>
    );
  }

  const quiz = practice.questions[index];
  const selected = quiz.options.indexOf(answers[quiz.key] ?? "");

  function answer(option: string) {
    if (!athleteId || quiz.key in answers) return false;
    const next = { ...answers, [quiz.key]: option };
    writeAnswers(athleteId, next);
    setAnswers(next);
    return true;
  }

  return (
    <section className={`panel today-preview-screen ${styles.briefing} ${styles.arenaShell}`}>
      <FightIQArena key={quiz.key} quiz={quiz} title={quiz.title} question={quiz.question}
        selected={selected} onAnswer={answer} label={`Question ${index + 1} of ${total}`} />
      {practice.scope !== "style" && (
        <p className={styles.note}>Questions for your style are coming. Until then, these are from {practice.scope === "sport" ? "your sport" : "every sport"}.</p>
      )}
      {selected >= 0 && (
        <button type="button" className="cta" onClick={() => {
          setIndex(index + 1);
          window.scrollTo({ top: 0 });
        }}>{index + 1 < total ? "Next" : "See results"}</button>
      )}
    </section>
  );
}

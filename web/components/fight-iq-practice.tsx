"use client";

import Link from "next/link";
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

function writeAnswers(athleteId: string, answers: Answers) {
  try { window.localStorage.setItem(`${PRACTICE_KEY}:${athleteId}`, JSON.stringify(answers)); } catch { /* in-memory only */ }
}

/** Open Fight IQ practice: the whole question rotation, not one a day.
 * Test rollout: admins and an allowlist; everyone else meets Fight IQ in Today's Watch. */
export function FightIQPracticeScreen() {
  const { session, me, isMeHydrated } = useAppSession();
  const token = session?.access_token;
  const athleteId = me?.profile.athlete_id;
  const allowed = me?.fight_iq_access === true;
  const [practice, setPractice] = useState<FightIQPractice | null>(null);
  const [failed, setFailed] = useState(false);
  const [answers, setAnswers] = useState<Answers>({});
  const [index, setIndex] = useState<number | null>(null);

  useEffect(() => {
    if (!token || !allowed || !athleteId) return;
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
  }, [token, allowed, athleteId]);

  if (!isMeHydrated) return <LoadingCard label="Loading Fight IQ" />;

  if (!allowed) {
    return (
      <section className="panel today-shell today-empty-state">
        <div className="today-hero-copy">
          <h1>Fight IQ</h1>
          <p className="muted">Fight IQ questions show up in Today&apos;s Watch. Check in to unlxck today&apos;s.</p>
        </div>
        <div className="today-action-row"><Link href="/today" className="cta">Go to Today</Link></div>
      </section>
    );
  }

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
    return (
      <section className={`panel today-preview-screen ${styles.briefing} ${styles.arenaShell}`}>
        <header>
          <p className="today-preview-meta">Fight IQ practice</p>
          <h1>{correct} / {total} sharp reads.</h1>
          <p className={styles.insight}>You&apos;ve worked through every question for your style. Go again to sharpen the ones you missed.</p>
        </header>
        <button type="button" className="cta" onClick={() => {
          writeAnswers(athleteId, {});
          setAnswers({});
          setIndex(0);
        }}>Practise again</button>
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
        selected={selected} onAnswer={answer} label={`Practice · ${index + 1} / ${total}`} />
      {practice.scope !== "style" && (
        <p className={styles.note}>No questions for your style yet, so these are from {practice.scope === "sport" ? "your sport" : "every sport"}.</p>
      )}
      {selected >= 0 && (
        <button type="button" className="cta" onClick={() => {
          setIndex(index + 1);
          window.scrollTo({ top: 0 });
        }}>{index + 1 < total ? "Next question" : "See your score"}</button>
      )}
    </section>
  );
}

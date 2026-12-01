"use client";

import { useLayoutEffect, useRef, useState, useSyncExternalStore, type CSSProperties } from "react";
import type { DailyWatch } from "@/lib/api-schema.generated";
import { UnlxckMark } from "@/components/brand/unlxck-mark";
import { useFadeThrough } from "@/components/fade-through";
import { UNLOCK_HAPTIC_MS, UNLOCK_TIMELINE } from "@/lib/brand/unlxck-mark";
import { InjuryDetailSheet } from "./injury-detail-sheet";
import styles from "./daily-watch-preview.module.css";

const STUDIED_KEY = "unlxck:watch-studied:v1";
const ANSWER_KEY = "unlxck:watch-answer:v1";

function readAnswer(key: string | undefined): string | null {
  if (!key) return null;
  try { return window.localStorage.getItem(key); } catch { return null; }
}

/** The day's Watch counts as viewed once its briefing is opened. Kept on this
 * device only: it is a nudge, not a record, so a failed read just reads unseen. */
function readStudied(day: string | undefined, athleteId: string | undefined): boolean {
  if (!day || !athleteId) return false;
  try { return window.localStorage.getItem(`${STUDIED_KEY}:${athleteId}`) === day; } catch { return false; }
}

function subscribeStorage(onChange: () => void): () => void {
  window.addEventListener("storage", onChange);
  return () => window.removeEventListener("storage", onChange);
}

function markStudied(day: string | undefined, athleteId: string | undefined) {
  if (!day || !athleteId) return;
  try { window.localStorage.setItem(`${STUDIED_KEY}:${athleteId}`, day); } catch { /* private mode: stay unseen */ }
}

export function DailyWatchPreview({ watch, day, athleteId, locked, saving, reveal, onPreviewSession }: {
  watch: DailyWatch; day?: string; athleteId?: string; locked: boolean; saving: boolean; reveal: boolean; onPreviewSession?: () => void;
}) {
  const [open, setOpen] = useState(false);
  // Read from storage without an effect; the server render reads unseen.
  const stored = useSyncExternalStore(subscribeStorage, () => readStudied(day, athleteId), () => false);
  const [openedNow, setOpenedNow] = useState(false);
  const quiz = watch.fight_iq;
  const answerKey = quiz && day && athleteId ? `${ANSWER_KEY}:${athleteId}:${day}:${quiz.key}` : undefined;
  const savedAnswer = useSyncExternalStore(subscribeStorage, () => readAnswer(answerKey), () => null);
  const [answerNow, setAnswerNow] = useState<string | null>(null);
  // Store the answer text so a saved choice keeps its meaning if order changes.
  const selected = quiz?.options.indexOf(savedAnswer ?? answerNow ?? "") ?? -1;
  const answered = selected >= 0;
  const studied = quiz ? answered : stored || openedNow;

  function answer(option: string) {
    if (!quiz || answered) return;
    const existing = readAnswer(answerKey);
    if (existing !== null && quiz.options.includes(existing)) return;
    if (answerKey) {
      try { window.localStorage.setItem(answerKey, option); } catch { /* retain the result in memory */ }
    }
    setAnswerNow(option);
    navigator.vibrate?.(UNLOCK_HAPTIC_MS);
  }
  const fadeThrough = useFadeThrough();
  const cover = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (saving || reveal) cover.current?.scrollIntoView({ block: "center", behavior: "instant" });
  }, [saving, reveal]);

  return (
    <section className={styles.watch} data-studied={studied || undefined} aria-labelledby="daily-watch-heading">
      <h2 id="daily-watch-heading" className={styles.kicker}>
        <svg className={styles.kickerIcon} viewBox="0 0 24 24" aria-hidden="true">
          <rect x="3" y="5" width="18" height="14" rx="2" fill="none" stroke="currentColor" strokeWidth="2" />
          <path d="M10 9.5v5l4.5-2.5z" fill="currentColor" />
        </svg>
        Today&apos;s Watch
      </h2>
      {!locked && (
        <button type="button" className={styles.open} aria-label="Open today's Watch"
          onClick={() => fadeThrough(() => {
            if (!quiz) { markStudied(day, athleteId); setOpenedNow(true); }
            setOpen(true);
          })} />
      )}
      <div className={styles.study} data-locked={locked || undefined} data-reveal={reveal || undefined}
        style={{ "--reveal-duration": `${UNLOCK_TIMELINE.durationMs}ms` } as CSSProperties}>
        <div className={styles.content} aria-hidden={locked || undefined}>
          <h3>{watch.title}</h3>
          <p>{watch.insight}</p>
          {/* Present while locked too (under the blur) so unlocking never
              changes the card's height. */}
          <p className={styles.status} aria-hidden="true">
            {studied
              ? <><span className={styles.tick}>✓</span> {quiz ? "View your result →" : "Viewed today"}</>
              : <>{quiz ? "Answer today’s question" : "Study today’s insight"} <span>→</span></>}
          </p>
        </div>
        <div ref={cover} className={styles.cover} aria-hidden={!locked || undefined}>
          <a href={locked ? "#today-checkin" : undefined} className={styles.unlock}>
            <UnlxckMark className={styles.mark} data-watch-mark size={38} duration={UNLOCK_TIMELINE.durationMs}
              unlocked={!locked} animate={reveal} haptics />
            {reveal ? "Unlxcked" : "Lxcked · Check in to unlxck"}
          </a>
        </div>
      </div>
      {open && !locked && (
        <InjuryDetailSheet title="Today's Watch" variant="screen" closeLabel="Back to Today"
          panelClassName={styles.screen} onClose={() => fadeThrough(() => setOpen(false))}>
          <div className={`today-preview-screen ${styles.briefing}`}>
            <header>
              <p className="today-preview-meta">{quiz ? "Fight IQ" : "Film study"}</p>
              <h1>{watch.title}</h1>
              <p className={styles.insight} id={quiz ? "fight-iq-question" : undefined}>{watch.insight}</p>
            </header>
            {quiz && (
              <>
                <div className={styles.options} role="group" aria-labelledby="fight-iq-question">
                  {quiz.options.map((option, index) => {
                    const correct = answered && index === quiz.correct_index;
                    const chosen = index === selected;
                    return (
                      <button key={option} type="button" className={styles.option}
                        aria-disabled={answered || undefined} tabIndex={answered && !chosen ? -1 : undefined}
                        data-result={correct ? "correct" : chosen ? "incorrect" : undefined}
                        onClick={() => answer(option)}>
                        {option}
                        {correct && <span>{chosen ? "Correct · Your answer" : "Correct answer"}</span>}
                        {chosen && !correct && <span>Your answer · Incorrect</span>}
                      </button>
                    );
                  })}
                </div>
                <div role="status" className="sr-only">
                  {answered && (selected === quiz.correct_index
                    ? "Correct."
                    : `Incorrect. Correct answer: ${quiz.options[quiz.correct_index]}`)}
                </div>
                {answered && (
                  <section className={styles.result}>
                    <h2>Explanation</h2>
                    <p>{quiz.explanation}</p>
                    <h2>Practical takeaway</h2>
                    <p className={styles.mission}>{quiz.takeaway}</p>
                  </section>
                )}
              </>
            )}
            {!quiz && watch.objective && (
              <section><h2>Your mission</h2><p className={styles.mission}>{watch.objective}</p></section>
            )}
            {!quiz && Boolean(watch.instructions?.length) && (
              <section><h2>Tactical cues</h2><ol>
                {watch.instructions.map((cue, index) => <li key={index}>{cue}</li>)}
              </ol></section>
            )}
            <button type="button" className="cta" onClick={() => fadeThrough(() => {
              setOpen(false);
              onPreviewSession?.();
            })}>{onPreviewSession ? "Preview today’s session" : "Back to Today"}</button>
          </div>
        </InjuryDetailSheet>
      )}
    </section>
  );
}

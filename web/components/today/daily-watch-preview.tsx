"use client";

import { useLayoutEffect, useRef, useState, useSyncExternalStore, type CSSProperties, type ReactNode } from "react";
import type { DailyWatch } from "@/lib/api-schema.generated";
import { ExerciseDemo } from "@/components/exercise-demo";
import { UnlxckMark } from "@/components/brand/unlxck-mark";
import { useFadeThrough } from "@/components/fade-through";
import { UNLOCK_HAPTIC_MS, UNLOCK_TIMELINE } from "@/lib/brand/unlxck-mark";
import { prefersReducedMotion } from "@/lib/reduced-motion";
import { InjuryDetailSheet } from "./injury-detail-sheet";
import { FightIQArena } from "./fight-iq-arena";
import { unlockFightIQAudio } from "@/lib/fight-iq-sound";
import type { LoadingTip } from "@/lib/loading-tips";
import styles from "./daily-watch-preview.module.css";

const STUDIED_KEY = "unlxck:watch-studied:v1";
const ANSWER_KEY = "unlxck:watch-answer:v1";
const NOTE_CLOSED_KEY = "unlxck:camp-note-closed:v1";
const MYTH_OPTIONS = ["Myth", "Fact"] as const;
const EDUCATION_CATEGORIES: Readonly<Partial<Record<string, string>>> = {
  CT: "Combat tactics",
  SC: "Strength and conditioning",
  SP: "Sport psychology",
  CS: "Combat science",
  RC: "Recovery",
  NU: "Nutrition",
};

function readAnswer(key: string | undefined, options: readonly string[] | undefined): string | null {
  if (!key || !options) return null;
  try {
    const value = window.localStorage.getItem(key);
    return value !== null && options.includes(value) ? value : null;
  } catch { return null; }
}

/** The day's Watch counts as viewed once its briefing is opened. Kept on this
 * device only: it is a nudge, not a record, so a failed read just reads unseen. */
function readStudied(day: string | undefined, storageKey: string | undefined): boolean {
  if (!day || !storageKey) return false;
  try { return window.localStorage.getItem(storageKey) === day; } catch { return false; }
}

function subscribeStorage(onChange: () => void): () => void {
  window.addEventListener("storage", onChange);
  return () => window.removeEventListener("storage", onChange);
}

function markStudied(day: string | undefined, storageKey: string | undefined) {
  if (!day || !storageKey) return;
  try { window.localStorage.setItem(storageKey, day); } catch { /* private mode: stay unseen */ }
}

/** The day's camp note was closed: hidden until tomorrow's note. */
function readNoteClosed(day: string | undefined, athleteId: string | undefined): boolean {
  if (!day || !athleteId) return false;
  try { return window.localStorage.getItem(`${NOTE_CLOSED_KEY}:${athleteId}`) === day; } catch { return false; }
}

export function DailyWatchPreview({ watch, day, athleteId, locked, saving, justSaved, onPreviewSession, note,
  renderTrigger, dialogTitle, closeLabel = "Back to Today" }: {
  watch: DailyWatch; day?: string; athleteId?: string; locked: boolean; saving?: boolean; justSaved?: boolean; onPreviewSession?: () => void;
  note?: LoadingTip | null;
  renderTrigger?: (open: () => void, studied: boolean) => ReactNode;
  dialogTitle?: string;
  closeLabel?: string;
}) {
  // Moving the day's Watch between columns mounts a new, already-unlocked preview.
  const [mountedLocked] = useState(locked);
  const reveal = mountedLocked && !locked && justSaved;
  const [open, setOpen] = useState(false);
  // Read from storage without an effect; the server render reads unseen.
  const educationKey = watch.education?.key;
  const studiedKey = athleteId ? `${STUDIED_KEY}:${athleteId}${educationKey ? `:${educationKey}` : ""}` : undefined;
  const stored = useSyncExternalStore(subscribeStorage, () => readStudied(day, studiedKey), () => false);
  const [openedNow, setOpenedNow] = useState(false);
  const noteClosedStored = useSyncExternalStore(subscribeStorage, () => readNoteClosed(day, athleteId), () => true);
  const [noteClosedNow, setNoteClosedNow] = useState(false);
  const [noteExpanded, setNoteExpanded] = useState(false);
  // How far a too-long note must travel to show its end; 0 when it fits.
  const [noteOverflow, setNoteOverflow] = useState(0);
  const noteLine = useRef<HTMLButtonElement>(null);
  const noteTrack = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    const line = noteLine.current, track = noteTrack.current;
    if (!line || !track) return;
    // The track's own width, not the button's scrollWidth, which Safari
    // misreports for buttons; re-measured once web fonts land.
    const measure = () => setNoteOverflow(Math.max(0, Math.ceil(track.scrollWidth - line.clientWidth)));
    const observer = new ResizeObserver(measure);
    observer.observe(line);
    observer.observe(track);
    void document.fonts?.ready.then(measure);
    return () => observer.disconnect();
  }, [note]);
  const showNote = Boolean(note) && !locked && !noteClosedStored && !noteClosedNow;
  const quiz = watch.fight_iq;
  const education = watch.education;
  const video = watch.video;
  const mythAnswer = education?.answer;
  const options = quiz?.options ?? (mythAnswer ? MYTH_OPTIONS : undefined);
  const cardKey = quiz?.key ?? education?.key;
  const answerKey = options && cardKey && day && athleteId ? `${ANSWER_KEY}:${athleteId}:${day}:${cardKey}` : undefined;
  const savedAnswer = useSyncExternalStore(subscribeStorage, () => readAnswer(answerKey, options), () => null);
  const [answerNow, setAnswerNow] = useState<string | null>(null);
  // Store the answer text so a saved choice keeps its meaning if order changes.
  const selected = options?.findIndex(option => option === (savedAnswer ?? answerNow)) ?? -1;
  const answered = selected >= 0;
  const mythCorrect = MYTH_OPTIONS[selected] === mythAnswer;
  const studied = options ? answered : stored || openedNow;

  function answer(option: string) {
    if (!options || answered) return false;
    if (readAnswer(answerKey, options) !== null) return false;
    if (answerKey) {
      try { window.localStorage.setItem(answerKey, option); } catch { /* retain the result in memory */ }
    }
    setAnswerNow(option);
    return true;
  }
  const fadeThrough = useFadeThrough();

  function openWatch() {
    if (locked) return;
    // A Fight IQ question's heartbeat needs audio unlocked in this tap.
    if (quiz) unlockFightIQAudio();
    fadeThrough(() => {
      if (!options) { markStudied(day, studiedKey); setOpenedNow(true); }
      setOpen(true);
    });
  }

  const cover = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (saving || reveal) cover.current?.scrollIntoView({ block: "center", behavior: "instant" });
  }, [saving, reveal]);

  return (
    <>
    {renderTrigger ? renderTrigger(openWatch, studied) : (
    <section className={styles.watch} data-studied={studied || undefined} aria-labelledby="daily-watch-heading">
      <h2 id="daily-watch-heading" className={styles.kicker}>
        <svg className={styles.kickerIcon} viewBox="0 0 24 24" aria-hidden="true">
          {options ? (
            <path d="M12 3v3m0 12v3M3 12h3m12 0h3M18 12a6 6 0 1 1-12 0 6 6 0 0 1 12 0Z"
              fill="none" stroke="currentColor" strokeWidth="2" />
          ) : education ? (
            <path d="M5 4h14v16H5zM8 8h8m-8 4h8m-8 4h5" fill="none" stroke="currentColor" strokeWidth="2" />
          ) : (
            <>
              <rect x="3" y="5" width="18" height="14" rx="2" fill="none" stroke="currentColor" strokeWidth="2" />
              <path d="M10 9.5v5l4.5-2.5z" fill="currentColor" />
            </>
          )}
        </svg>
        Today&apos;s Watch
      </h2>
      {!locked && (
        <button type="button" className={styles.open} aria-label="Open today's Watch"
          onClick={openWatch} />
      )}
      <div className={styles.study} data-locked={locked || undefined} data-reveal={reveal || undefined}
        style={{ "--reveal-duration": `${UNLOCK_TIMELINE.durationMs}ms` } as CSSProperties}>
        <div className={styles.content} aria-hidden={locked || undefined}>
          <h3>{watch.title}</h3>
          {/* Present while locked too (under the blur) so unlocking never
              changes the card's height. */}
          <p className={styles.status} aria-hidden="true">
            {studied
              ? <><span className={styles.tick}>✓</span> {options ? "View result →" : "Viewed today"}</>
              : <>{options ? "Answer today’s question" : "Study today’s insight"} <span>→</span></>}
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
    </section>
    )}
      {open && !locked && (
        <InjuryDetailSheet title={dialogTitle ?? (video ? "Tactical Watch" : education ? watch.title : "Today's Watch")} variant="screen" closeLabel={closeLabel}
          panelClassName={styles.screen} onClose={() => fadeThrough(() => setOpen(false))}>
          <div className={`today-preview-screen ${styles.briefing} ${quiz ? styles.arenaShell : education ? styles.education : video ? styles.videoLesson : ""}`}>
            {quiz ? <FightIQArena quiz={quiz} title={watch.title} question={watch.insight}
              selected={selected} onAnswer={answer} /> : education ? (
              <div className={styles.educationBody}>
                <p className={styles.category}>{EDUCATION_CATEGORIES[education.key.split("-")[0]] ?? "Daily insight"}</p>
                <h1 id="daily-watch-statement" className={styles.statement}>{watch.insight}</h1>
                {mythAnswer && (
                  <div className={`${styles.options} ${styles.choices}`} role="group" aria-labelledby="daily-watch-statement">
                    {MYTH_OPTIONS.map((option, index) => {
                      const outcome = !answered ? undefined : option === mythAnswer ? "correct" : index === selected ? "incorrect" : undefined;
                      const check = answered ? outcome === "correct" : option === "Fact";
                      return <button key={option} type="button" className={styles.option} aria-disabled={answered || undefined}
                        data-result={outcome} onClick={() => {
                          if (answer(option) && !prefersReducedMotion()) navigator.vibrate?.(option === mythAnswer ? UNLOCK_HAPTIC_MS : 8);
                        }}>
                        <svg viewBox="0 0 24 24" aria-hidden="true" className={styles.choiceMark}
                          data-hidden={answered && !outcome || undefined}>
                          <path d={check ? "m5 12 4 4L19 6" : "m6 6 12 12M18 6 6 18"} />
                        </svg>
                        {option}
                        {outcome && <span className="sr-only">{outcome === "correct" ? "Correct answer" : "Incorrect"}</span>}
                      </button>;
                    })}
                  </div>
                )}
                <div className={styles.explanation} aria-live={mythAnswer ? "polite" : undefined}>
                  {(!mythAnswer || answered) && (
                    <div className={`${styles.lesson} ${answerNow !== null ? styles.result : ""}`}>
                      {mythAnswer && <h2 data-result={mythCorrect ? "correct" : "incorrect"}>{mythCorrect ? "Correct" : "Not quite"}</h2>}
                      <p>{education.explanation}</p>
                    </div>
                  )}
                </div>
              </div>
            ) : video ? (
              <>
                <header>
                  <p className={styles.videoCategory}>
                    {video.sport === "mma" ? "MMA" : video.sport.replaceAll("_", " ")} · {video.category}
                  </p>
                  <h1>{watch.title}</h1>
                </header>
                <div className={styles.tacticalPlayer}>
                  <ExerciseDemo key={video.key} exerciseName={watch.title}
                    media={{...video, provider: "youtube", source: "curated"}} preview presentation="tactical-watch" />
                </div>
                <div className={styles.videoNotes}>
                  <div><h2>What to observe</h2><p>{watch.instructions[0]}</p></div>
                  <div><h2>Why it works</h2><p>{watch.insight}</p></div>
                  {watch.objective && (
                    <div className={styles.videoMission}><h2>Your mission</h2><p>{watch.objective}</p></div>
                  )}
                </div>
              </>
            ) : <><header>
              <p className="today-preview-meta">Film study</p>
              <h1>{watch.title}</h1>
              <p className={styles.insight}>{watch.insight}</p>
            </header>
            {watch.objective && (
              <section><h2>Your mission</h2><p className={styles.mission}>{watch.objective}</p></section>
            )}
            {Boolean(watch.instructions?.length) && (
              <section><h2>Tactical cues</h2><ol>
                {watch.instructions.map((cue, index) => <li key={index}>{cue}</li>)}
              </ol></section>
            )}
            </>}
            {(!education || onPreviewSession) && <button type="button" className={mythAnswer && !answered ? "secondary-button" : "cta"} onClick={() => fadeThrough(() => {
              setOpen(false);
              onPreviewSession?.();
            })}>{onPreviewSession ? (education ? "Preview session" : "Preview today’s session") : closeLabel}</button>}
          </div>
        </InjuryDetailSheet>
      )}
    {showNote && note && (
      <aside className={styles.campNote} aria-label="Camp note">
        <button ref={noteLine} type="button" className={styles.campNoteText} aria-expanded={noteExpanded}
          data-expanded={noteExpanded || undefined} data-scroll={!noteExpanded && noteOverflow > 0 || undefined}
          style={{ "--note-travel": `-${noteOverflow}px`, "--note-scroll": `${6 + noteOverflow / 30}s` } as CSSProperties}
          onClick={() => setNoteExpanded(value => !value)}>
          <span ref={noteTrack} className={styles.campNoteTrack}>
            <span className={styles.campNoteLabel}>Camp note</span> {note.text}
          </span>
        </button>
        <button type="button" className={styles.campNoteClose} aria-label="Close camp note"
          onClick={() => {
            if (day && athleteId) {
              try { window.localStorage.setItem(`${NOTE_CLOSED_KEY}:${athleteId}`, day); } catch { /* closed for this visit */ }
            }
            setNoteClosedNow(true);
          }}>
          <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" /></svg>
        </button>
      </aside>
    )}
    </>
  );
}

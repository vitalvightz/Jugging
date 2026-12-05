"use client";

import { useLayoutEffect, useRef, useState, useSyncExternalStore, type CSSProperties } from "react";
import type { DailyWatch } from "@/lib/api-schema.generated";
import { UnlxckMark } from "@/components/brand/unlxck-mark";
import { useFadeThrough } from "@/components/fade-through";
import { UNLOCK_TIMELINE } from "@/lib/brand/unlxck-mark";
import { InjuryDetailSheet } from "./injury-detail-sheet";
import { FightIQArena } from "./fight-iq-arena";
import { unlockFightIQAudio } from "@/lib/fight-iq-sound";
import type { LoadingTip } from "@/lib/loading-tips";
import styles from "./daily-watch-preview.module.css";

const STUDIED_KEY = "unlxck:watch-studied:v1";
const ANSWER_KEY = "unlxck:watch-answer:v1";
const NOTE_CLOSED_KEY = "unlxck:camp-note-closed:v1";

function readAnswer(key: string | undefined, options: readonly string[] | undefined): string | null {
  if (!key || !options) return null;
  try {
    const value = window.localStorage.getItem(key);
    return value !== null && options.includes(value) ? value : null;
  } catch { return null; }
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

/** The day's camp note was closed: hidden until tomorrow's note. */
function readNoteClosed(day: string | undefined, athleteId: string | undefined): boolean {
  if (!day || !athleteId) return false;
  try { return window.localStorage.getItem(`${NOTE_CLOSED_KEY}:${athleteId}`) === day; } catch { return false; }
}

export function DailyWatchPreview({ watch, day, athleteId, locked, saving, justSaved, onPreviewSession, note }: {
  watch: DailyWatch; day?: string; athleteId?: string; locked: boolean; saving: boolean; justSaved: boolean; onPreviewSession?: () => void;
  note?: LoadingTip | null;
}) {
  // Moving the day's Watch between columns mounts a new, already-unlocked preview.
  const [mountedLocked] = useState(locked);
  const reveal = mountedLocked && !locked && justSaved;
  const [open, setOpen] = useState(false);
  // Read from storage without an effect; the server render reads unseen.
  const stored = useSyncExternalStore(subscribeStorage, () => readStudied(day, athleteId), () => false);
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
  const answerKey = quiz && day && athleteId ? `${ANSWER_KEY}:${athleteId}:${day}:${quiz.key}` : undefined;
  const savedAnswer = useSyncExternalStore(subscribeStorage, () => readAnswer(answerKey, quiz?.options), () => null);
  const [answerNow, setAnswerNow] = useState<string | null>(null);
  // Store the answer text so a saved choice keeps its meaning if order changes.
  const selected = quiz?.options.indexOf(savedAnswer ?? answerNow ?? "") ?? -1;
  const answered = selected >= 0;
  const studied = quiz ? answered : stored || openedNow;

  function answer(option: string) {
    if (!quiz || answered) return false;
    if (readAnswer(answerKey, quiz.options) !== null) return false;
    if (answerKey) {
      try { window.localStorage.setItem(answerKey, option); } catch { /* retain the result in memory */ }
    }
    setAnswerNow(option);
    return true;
  }
  const fadeThrough = useFadeThrough();
  const cover = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (saving || reveal) cover.current?.scrollIntoView({ block: "center", behavior: "instant" });
  }, [saving, reveal]);

  return (
    <>
    <section className={styles.watch} data-studied={studied || undefined} aria-labelledby="daily-watch-heading">
      <h2 id="daily-watch-heading" className={styles.kicker}>
        <svg className={styles.kickerIcon} viewBox="0 0 24 24" aria-hidden="true">
          {quiz ? (
            <path d="M12 3v3m0 12v3M3 12h3m12 0h3M18 12a6 6 0 1 1-12 0 6 6 0 0 1 12 0Z"
              fill="none" stroke="currentColor" strokeWidth="2" />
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
          onClick={() => {
            // A Fight IQ question's heartbeat needs audio unlocked in this tap.
            if (quiz) unlockFightIQAudio();
            fadeThrough(() => {
              if (!quiz) { markStudied(day, athleteId); setOpenedNow(true); }
              setOpen(true);
            });
          }} />
      )}
      <div className={styles.study} data-locked={locked || undefined} data-reveal={reveal || undefined}
        style={{ "--reveal-duration": `${UNLOCK_TIMELINE.durationMs}ms` } as CSSProperties}>
        <div className={styles.content} aria-hidden={locked || undefined}>
          <h3>{watch.title}</h3>
          {/* Present while locked too (under the blur) so unlocking never
              changes the card's height. */}
          <p className={styles.status} aria-hidden="true">
            {studied
              ? <><span className={styles.tick}>✓</span> {quiz ? "View result →" : "Viewed today"}</>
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
          <div className={`today-preview-screen ${styles.briefing} ${quiz ? styles.arenaShell : ""}`}>
            {quiz ? <FightIQArena quiz={quiz} title={watch.title} question={watch.insight}
              selected={selected} onAnswer={answer} /> : <><header>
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
            <button type="button" className="cta" onClick={() => fadeThrough(() => {
              setOpen(false);
              onPreviewSession?.();
            })}>{onPreviewSession ? "Preview today’s session" : "Back to Today"}</button>
          </div>
        </InjuryDetailSheet>
      )}
    </section>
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

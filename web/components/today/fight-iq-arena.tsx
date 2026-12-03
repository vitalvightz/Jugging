"use client";

import { useEffect, useRef, useState, useSyncExternalStore, type CSSProperties, type ReactNode } from "react";
import type { DailyWatchQuestion } from "@/lib/api-schema.generated";
import { UNLOCK_HAPTIC_MS, UNLOCK_TIMELINE } from "@/lib/brand/unlxck-mark";
import { UnlxckMark } from "@/components/brand/unlxck-mark";
import { questionTag, verdict, type MarkerState } from "@/lib/fight-iq-practice";
import { UnlockGlitchText } from "@/components/unlock-glitch-text";
import { heartbeatBpm, playAnswer, playHeartbeat, playPick, playRoundBell, setSoundOn, soundOn, subscribeSound } from "@/lib/fight-iq-sound";
import styles from "./daily-watch-preview.module.css";

const MARKER_LABEL: Record<MarkerState, string> = {
  correct: "correct", incorrect: "missed", current: "current question", upcoming: "to come",
};

/** One marker per question in the set, filled green or red as answers land. */
export function FightIQMarkers({ states }: { states: readonly MarkerState[] }) {
  return <ol className={styles.markers} aria-label="Set progress">
    {states.map((state, index) => <li key={index} data-state={state}>
      <span className={styles.srOnly}>Question {index + 1}: {MARKER_LABEL[state]}</span>
    </li>)}
  </ol>;
}

function Emblem({ outcome }: { outcome: "ready" | "correct" | "incorrect" }) {
  return <div className={styles.hero} aria-hidden="true"><svg viewBox="0 0 120 120" fill="none" data-outcome={outcome}>
    <path d="M60 5 107 32v56l-47 27-47-27V32Z" stroke="var(--border-default)" />
    <path className={styles.scan} pathLength="1" d="M60 5 107 32v56l-47 27-47-27V32Z" stroke="currentColor" strokeWidth="1.5" />
    <path d="M60 14 99 37v46l-39 23-39-23V37Z" fill="var(--bg-panel)" stroke="currentColor" strokeWidth="2" />
    <path className={styles.sights} d="M34 46V34h12m28 0h12v12m0 28v12H74m-28 0H34V74" stroke="var(--text-secondary)" strokeWidth="2" />
    {outcome === "ready" && <path d="m40 65 19-23v15h21L61 80V65Z" fill="currentColor" />}
    {outcome === "correct" && <path className={styles.check} pathLength="1" d="m43 59 11 12 24-26" stroke="currentColor" strokeWidth="5" />}
    {outcome === "incorrect" && <path d="m49 49 22 22m0-22L49 71" stroke="currentColor" strokeWidth="4" />}
  </svg></div>;
}

export function FightIQArena({ quiz, title, question, selected, onAnswer, label = "Daily challenge", markers, turn = 0 }: {
  quiz: DailyWatchQuestion; title: string; question: string; selected: number; onAnswer: (option: string) => boolean; label?: string;
  /** Practice sets show five answer markers in place of the single progress rule. */
  markers?: readonly MarkerState[];
  /** Position in the set, so the result line varies across it. */
  turn?: number;
}) {
  const [impact, setImpact] = useState(false);
  const sound = useSyncExternalStore(subscribeSound, soundOn, () => true);
  // Two steps: pick an option (changeable), then lock it in.
  const [picked, setPicked] = useState<number | null>(null);
  // Pressure while the question waits: a heartbeat that quickens until the
  // answer is locked in. Follows the sound switch; silent in the background.
  const waiting = sound && selected < 0;
  // When this question began (the arena is keyed per question), so toggling
  // sound off and on carries on the ramp rather than restarting it.
  const askedAt = useRef<number | null>(null);
  useEffect(() => {
    if (!waiting) return;
    askedAt.current ??= performance.now();
    const started = askedAt.current;
    let live = true;
    let timer = 0;
    const beat = () => {
      const bpm = heartbeatBpm(performance.now() - started);
      if (!document.hidden) void playHeartbeat(bpm, () => live && !document.hidden);
      timer = window.setTimeout(beat, 60_000 / bpm);
    };
    timer = window.setTimeout(beat, 500);
    return () => { live = false; window.clearTimeout(timer); };
  }, [waiting]);
  const result = selected >= 0 && !impact;
  const correct = selected === quiz.correct_index;
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (!impact) return;
    const timer = window.setTimeout(() => setImpact(false), 520);
    return () => clearTimeout(timer);
  }, [impact]);
  useEffect(() => {
    if (!result) return;
    const frame = window.requestAnimationFrame(() => heading.current?.focus());
    return () => window.cancelAnimationFrame(frame);
  }, [result]);

  function pick(index: number) {
    if (selected >= 0 || index === picked) return;
    setPicked(index);
    if (sound) void playPick();
    if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) navigator.vibrate?.(8);
  }

  function choose(index: number) {
    if (!onAnswer(quiz.options[index])) return;
    if (sound) void playAnswer(index === quiz.correct_index);
    if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      setImpact(true);
      navigator.vibrate?.(index === quiz.correct_index ? UNLOCK_HAPTIC_MS : [15, 45, 15]);
    }
  }

  const { sport, style, number } = questionTag(quiz.key);
  return <div className={styles.arena}>
    <div className={styles.bar}><strong>UNLXCK / IQ</strong>
      <button type="button" aria-pressed={sound} onClick={() => {
        setSoundOn(!sound);
      }}>Sound {sound ? "on" : "off"}</button></div>
    {/* Stage and play sit one above the other on a phone (display: contents)
        and side by side on a desktop screen. */}
    <div className={styles.stage}>
      <Emblem outcome={selected < 0 ? "ready" : correct ? "correct" : "incorrect"} />
      <div className={styles.meta}><span>{sport} / {style}</span><span>{markers ? label : result ? "Completed" : label}</span></div>
      {markers ? <FightIQMarkers states={markers} /> : <div className={styles.rule} data-complete={result} />}
      {result ? <div className={styles.result}>
        <p className={styles.meta}>{correct ? "Correct decision" : "Not quite"}</p>
        <h1 ref={heading} tabIndex={-1}>{verdict(correct, turn)}</h1>
      </div> : <>
        <p className={styles.meta}>Fight IQ{number && ` / ${number.replace(/^0+(?=\d{2})/, "")}`}</p>
        <h1>{title}</h1><p id="fight-iq-question" className={styles.insight}>{question}</p>
      </>}
    </div>
    <div className={styles.play}>
      {result ? <div className={styles.result}>
        {!correct && <><h2>Your decision</h2><p>{quiz.options[selected]}</p></>}
        <h2>Correct decision</h2><p className={styles.right}>{quiz.options[quiz.correct_index]}</p>
        <h2>The reason</h2><p>{quiz.explanation}</p>
        {/* The lesson decrypts a beat after the verdict lands, so it reads as the
            payoff. Screen readers get the plain text straight away. */}
        <h2>Take into training</h2><p className={styles.takeaway}>
          <span className="sr-only">{quiz.takeaway}</span>
          <UnlockGlitchText text={quiz.takeaway} delayMs={1500} durationMs={1200} />
        </p>
      </div> : <>
        <div className={styles.options} role="group" aria-labelledby="fight-iq-question">
          {quiz.options.map((option, index) => {
            const outcome = selected < 0 ? undefined : index === quiz.correct_index ? "correct" : index === selected ? "incorrect" : undefined;
            const isPicked = selected < 0 && picked === index;
            return <button key={option} type="button" className={styles.option} aria-disabled={selected >= 0 || undefined}
              aria-pressed={selected < 0 ? isPicked : undefined} data-picked={isPicked || undefined}
              data-result={outcome} onClick={() => pick(index)}>
              <b aria-hidden="true">{String.fromCharCode(65 + index)}</b><div>{option}
                {outcome && <span>{outcome === "correct" ? "Correct answer" : "Your answer · Incorrect"}</span>}</div>
            </button>;
          })}
        </div><p className={styles.note}>One decision. Make it count.</p>
        {selected < 0 && <button type="button" className={`cta ${styles.lockIn}`} disabled={picked === null}
          onClick={() => { if (picked !== null) choose(picked); }}>
          Lxck in answer
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 5 7 7-7 7" /></svg>
        </button>}
      </>}
    </div>
  </div>;
}

export type FightIQArea = { category: string; label: string; correct: number; answered: number };

/** A finished set or run, in the arena's own frame: score, verdict, then each area. */
export function FightIQSummary({ kicker, heading, score, outcome, note, best, workOn, areas, children }: {
  kicker: string; heading: string; score: string; outcome: "correct" | "ready"; note: string;
  best: FightIQArea | null; workOn: FightIQArea | null; areas: FightIQArea[]; children: ReactNode;
}) {
  // Like a question's result, move focus to the new heading so keyboard and
  // screen-reader users land on the summary rather than losing their place.
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    const frame = window.requestAnimationFrame(() => title.current?.focus());
    return () => window.cancelAnimationFrame(frame);
  }, [heading]);
  return <div className={styles.arena}>
    <div className={styles.bar}><strong>UNLXCK / IQ</strong></div>
    <Emblem outcome={outcome} />
    <div className={styles.meta}><span>{kicker}</span><span>Completed</span></div>
    <div className={styles.rule} data-complete="true" />
    <div className={styles.result}>
      <p className={styles.meta}>{score}</p>
      <h1 ref={title} tabIndex={-1}>{heading}</h1>
      <p>{note}</p>
      {best && <><h2>Best</h2><p className={styles.right}>{best.label}</p></>}
      {workOn && <><h2>Work on</h2><p className={styles.takeaway}>{workOn.label}</p></>}
      {areas.length > 0 && <><h2>By area</h2>
        <ul className={styles.areas} aria-label="Accuracy by area">
          {areas.map(area => <li key={area.category}>
            <div className={styles.meta}><span>{area.label}</span><span>{area.correct} of {area.answered}</span></div>
            <div className={styles.rule} style={{ "--rule-fill": `${Math.round((area.correct / area.answered) * 100)}%` } as CSSProperties} />
          </li>)}
        </ul></>}
    </div>
    {children}
  </div>;
}

/** The end of a five-question set: the unlock mark plays, the score lands as a
 * percentage, the five markers recap the set, then one thing to train. */
export function FightIQSetResults({ kicker, correct, answered, markers, takeaway, workOn, children }: {
  kicker: string; correct: number; answered: number; markers: readonly MarkerState[];
  takeaway: { takeaway: string; missed: boolean } | null; workOn: FightIQArea | null; children: ReactNode;
}) {
  const accuracy = answered ? correct / answered : 0;
  const percent = Math.round(accuracy * 100);
  const title = useRef<HTMLHeadingElement>(null);
  const [revealed, setRevealed] = useState(false);
  // The score counts up from 0, and the round bell rings as it lands.
  const [shown, setShown] = useState(0);
  useEffect(() => {
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let frame = 0;
    let onScreen = true;
    const land = () => {
      setShown(percent);
      if (soundOn()) void playRoundBell(() => onScreen && soundOn());
      if (!reduce) navigator.vibrate?.(accuracy >= 0.6 ? [UNLOCK_HAPTIC_MS, 60, UNLOCK_HAPTIC_MS] : UNLOCK_HAPTIC_MS);
    };
    // Let the mark unlock first, then reveal the score and count it up.
    const timer = window.setTimeout(() => {
      setRevealed(true);
      window.requestAnimationFrame(() => title.current?.focus());
      if (reduce || percent === 0) return land();
      const start = performance.now();
      const count = (now: number) => {
        const t = Math.min(1, (now - start) / 900);
        if (t >= 1) return land();
        setShown(Math.round(percent * (1 - (1 - t) ** 3)));
        frame = window.requestAnimationFrame(count);
      };
      frame = window.requestAnimationFrame(count);
    }, reduce ? 0 : Math.round(UNLOCK_TIMELINE.durationMs * 0.6));
    return () => { onScreen = false; clearTimeout(timer); window.cancelAnimationFrame(frame); };
  }, [accuracy, percent]);
  return <div className={styles.arena}>
    <div className={styles.bar}><strong>UNLXCK / IQ</strong></div>
    <div className={styles.unlock} aria-hidden="true">
      <UnlxckMark size={86} unlocked animate duration={UNLOCK_TIMELINE.durationMs} />
    </div>
    <div className={styles.meta}><span>{kicker}</span><span>{correct} of {answered} correct</span></div>
    <FightIQMarkers states={markers} />
    <div className={styles.result} data-revealed={revealed || undefined}>
      {/* Named by the final score, so the count-up is never read out mid-way. */}
      <h1 ref={title} tabIndex={-1} className={styles.score} aria-label={`${percent}%`}>
        {shown}<span className={styles.percent}>%</span>
      </h1>
      <p className={styles.meta}>Accuracy</p>
      {takeaway && <><h2>{takeaway.missed ? "Take into training" : "Keep doing this"}</h2>
        <p className={styles.takeaway}>{takeaway.takeaway}</p></>}
      {workOn && <><h2>Work on</h2><p>{workOn.label}</p></>}
    </div>
    {children}
  </div>;
}

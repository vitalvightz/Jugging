"use client";

import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import type { DailyWatchQuestion } from "@/lib/api-schema.generated";
import { UNLOCK_HAPTIC_MS } from "@/lib/brand/unlxck-mark";
import styles from "./daily-watch-preview.module.css";

let context: AudioContext | undefined;
async function playAnswer(correct: boolean) {
  try {
    context ??= new AudioContext();
    await context.resume();
    const start = context.currentTime;
    for (const [offset, hz, duration] of [[0, 440, .085], [.095, correct ? 660 : 330, .17]]) {
      const tone = context.createOscillator();
      const gain = context.createGain();
      const at = start + offset;
      tone.frequency.value = hz;
      gain.gain.setValueAtTime(.0001, at);
      gain.gain.exponentialRampToValueAtTime(.075, at + .009);
      gain.gain.exponentialRampToValueAtTime(.0001, at + duration);
      tone.connect(gain).connect(context.destination);
      tone.onended = () => { tone.disconnect(); gain.disconnect(); };
      tone.start(at);
      tone.stop(at + duration);
    }
  } catch { /* Audio availability never delays the result. */ }
}

function Emblem({ outcome }: { outcome: "ready" | "correct" | "incorrect" }) {
  return <div className={styles.hero} aria-hidden="true"><svg viewBox="0 0 120 120" fill="none" data-outcome={outcome}>
    <path d="M60 5 107 32v56l-47 27-47-27V32Z" stroke="var(--border-default)" />
    <path d="M60 14 99 37v46l-39 23-39-23V37Z" fill="var(--bg-panel)" stroke="currentColor" strokeWidth="2" />
    <path className={styles.sights} d="M34 46V34h12m28 0h12v12m0 28v12H74m-28 0H34V74" stroke="var(--text-secondary)" strokeWidth="2" />
    {outcome === "ready" && <path d="m40 65 19-23v15h21L61 80V65Z" fill="currentColor" />}
    {outcome === "correct" && <path className={styles.check} pathLength="1" d="m43 59 11 12 24-26" stroke="currentColor" strokeWidth="5" />}
    {outcome === "incorrect" && <path d="m49 49 22 22m0-22L49 71" stroke="currentColor" strokeWidth="4" />}
  </svg></div>;
}

export function FightIQArena({ quiz, title, question, selected, onAnswer, label = "Daily challenge" }: {
  quiz: DailyWatchQuestion; title: string; question: string; selected: number; onAnswer: (option: string) => boolean; label?: string;
}) {
  const [impact, setImpact] = useState(false);
  const [sound, setSound] = useState(() => {
    try { return localStorage.getItem("unlxck:fight-iq:sound") !== "off"; } catch { return true; }
  });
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

  function choose(index: number) {
    if (!onAnswer(quiz.options[index])) return;
    if (sound) void playAnswer(index === quiz.correct_index);
    if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      setImpact(true);
      navigator.vibrate?.(index === quiz.correct_index ? UNLOCK_HAPTIC_MS : [15, 45, 15]);
    }
  }

  const [sport, style, number] = quiz.key.split(".");
  return <div className={styles.arena}>
    <div className={styles.bar}><strong>UNLXCK / IQ</strong>
      <button type="button" aria-pressed={sound} onClick={() => {
        setSound(!sound);
        try { localStorage.setItem("unlxck:fight-iq:sound", sound ? "off" : "on"); } catch { /* in-memory preference */ }
      }}>Sound {sound ? "on" : "off"}</button></div>
    <Emblem outcome={selected < 0 ? "ready" : correct ? "correct" : "incorrect"} />
    <div className={styles.meta}><span>{sport} / {style?.replaceAll("_", " ")}</span><span>{result ? "Completed" : label}</span></div>
    <div className={styles.rule} data-complete={result} />
    {result ? <div className={styles.result}>
      <p className={styles.meta}>{correct ? "Correct decision" : "Not quite"}</p>
      <h1 ref={heading} tabIndex={-1}>{correct ? "Sharp read." : "Read. Adapt."}</h1>
      {!correct && <><h2>Your decision</h2><p>{quiz.options[selected]}</p></>}
      <h2>Correct decision</h2><p className={styles.right}>{quiz.options[quiz.correct_index]}</p>
      <h2>The reason</h2><p>{quiz.explanation}</p>
      <h2>Take into training</h2><p className={styles.takeaway}>{quiz.takeaway}</p>
    </div> : <>
      <p className={styles.meta}>Fight IQ{number && ` / ${number.replace(/^0+(?=\d{2})/, "")}`}</p>
      <h1>{title}</h1><p id="fight-iq-question" className={styles.insight}>{question}</p>
      <div className={styles.options} role="group" aria-labelledby="fight-iq-question">
        {quiz.options.map((option, index) => {
          const outcome = selected < 0 ? undefined : index === quiz.correct_index ? "correct" : index === selected ? "incorrect" : undefined;
          return <button key={option} type="button" className={styles.option} aria-disabled={selected >= 0 || undefined}
            data-result={outcome} onClick={() => choose(index)}>
            <b aria-hidden="true">{String.fromCharCode(65 + index)}</b><div>{option}
              {outcome && <span>{outcome === "correct" ? "Correct answer" : "Your answer · Incorrect"}</span>}</div>
          </button>;
        })}
      </div><p className={styles.note}>One decision. No time limit.</p>
    </>}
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

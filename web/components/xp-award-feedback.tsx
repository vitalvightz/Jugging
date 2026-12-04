"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { useToast, useToastIdle } from "@/components/toast-provider";
import { useXp, type XpFeedbackEvent } from "@/components/xp-provider";

/** Let the action's own confirmation land before the reward follows it. */
const ROUTINE_DELAY_MS = 500;
/** Pause after the toasts clear so the level-up arrives on a quiet screen. */
const LEVEL_UP_SETTLE_MS = 400;
/** Never hold a level-up back longer than this, even if toasts keep coming. */
const LEVEL_UP_MAX_WAIT_MS = 3_500;
const LEVEL_UP_VISIBLE_MS = 7_000;
/** Matches xp-level-up-exit in xp-interface.css. */
const LEVEL_UP_EXIT_MS = 260;

/** Matches xp-recovery-exit in xp-interface.css. */
const RECOVERY_EXIT_MS = 260;

type LevelUpEvent = Extract<XpFeedbackEvent, { kind: "level_up" }>;

export function XpAwardFeedback() {
  const { feedback, dismissFeedback } = useXp();
  const { showToast } = useToast();
  const pathname = usePathname();
  const levelUpOffRoute = feedback?.kind === "level_up" && feedback.pathname && feedback.pathname !== pathname;

  useEffect(() => {
    if (levelUpOffRoute) {
      dismissFeedback();
      return;
    }
    if (feedback?.kind === "streak") {
      showToast(`${feedback.days}-day training streak`, { tone: "success", durationMs: 4_500, delayMs: ROUTINE_DELAY_MS, unlock: true });
      dismissFeedback();
      return;
    }
    if (!feedback || feedback.kind !== "routine") return;
    showToast(`+${feedback.amount} XP: ${feedback.label}`, {
      tone: "success",
      durationMs: 4_500,
      delayMs: ROUTINE_DELAY_MS,
      unlock: feedback.unlock,
      merge: { suffix: `+${feedback.amount} XP`, keys: feedback.actions },
    });
    dismissFeedback();
  }, [dismissFeedback, feedback, levelUpOffRoute, showToast]);

  if (feedback?.kind === "completion") {
    return <CompletionFeedback activity={feedback.activity} amount={feedback.amount} onDone={dismissFeedback} />;
  }

  if (!feedback || feedback.kind !== "level_up" || levelUpOffRoute) return null;

  return (
    <LevelUpFeedback
      key={`${feedback.level}:${feedback.awardIds.join(",")}`}
      feedback={feedback}
      onDone={dismissFeedback}
    />
  );
}

function LevelUpFeedback({ feedback, onDone }: { feedback: LevelUpEvent; onDone: () => void }) {
  const toastsIdle = useToastIdle();
  const [phase, setPhase] = useState<"waiting" | "shown" | "leaving">("waiting");
  const [hasFocus, setHasFocus] = useState(false);
  const reveal = useCallback(() => setPhase((current) => (current === "waiting" ? "shown" : current)), []);
  const close = useCallback(() => setPhase("leaving"), []);

  useEffect(() => {
    const timer = window.setTimeout(reveal, LEVEL_UP_MAX_WAIT_MS);
    return () => window.clearTimeout(timer);
  }, [reveal]);

  useEffect(() => {
    if (phase !== "waiting" || !toastsIdle) return;
    const timer = window.setTimeout(reveal, LEVEL_UP_SETTLE_MS);
    return () => window.clearTimeout(timer);
  }, [phase, reveal, toastsIdle]);

  useEffect(() => {
    if (phase === "shown" && !hasFocus) {
      const timer = window.setTimeout(close, LEVEL_UP_VISIBLE_MS);
      return () => window.clearTimeout(timer);
    }
    if (phase === "leaving") {
      const timer = window.setTimeout(onDone, LEVEL_UP_EXIT_MS);
      return () => window.clearTimeout(timer);
    }
  }, [close, hasFocus, onDone, phase]);

  return (
    <>
      <p className="sr-only" role="status">
        {phase === "shown" ? `Level ${feedback.level} unlocked. ${feedback.title}.` : ""}
      </p>
      {phase !== "waiting" ? (
        <section
          className={`xp-level-up-feedback${phase === "leaving" ? " is-leaving" : ""}`}
          role="dialog"
          aria-modal="false"
          aria-labelledby="xp-level-up-title"
          onFocus={() => setHasFocus(true)}
          onBlur={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget)) setHasFocus(false);
          }}
        >
          <Link
            className="xp-level-up-action"
            href="/progress"
            aria-label={`View progress for level ${feedback.level}, ${feedback.title}`}
            onClick={onDone}
          >
            <div className="xp-level-up-medal" aria-hidden="true">{feedback.level}</div>
            <div>
              <p className="xp-level-up-kicker">Level up</p>
              <h2 id="xp-level-up-title">
                <span className="sr-only">Level {feedback.level} unlocked. </span>
                {feedback.title}
              </h2>
            </div>
            <span className="xp-level-up-arrow" aria-hidden="true">→</span>
          </Link>
          <button
            type="button"
            className="xp-level-up-dismiss"
            onClick={close}
            aria-label="Dismiss level-up message"
          >
            <span aria-hidden="true">×</span>
          </button>
        </section>
      ) : null}
    </>
  );
}

/**
 * Full-screen confirmation for a completed session or daily rehab routine.
 * It stays until dismissed, then focus returns to where the athlete was.
 */
function CompletionFeedback({ activity, amount, onDone }: { activity: "rehab" | "session"; amount: number; onDone: () => void }) {
  const isRehab = activity === "rehab";
  const [leaving, setLeaving] = useState(false);
  const continueRef = useRef<HTMLButtonElement>(null);
  const close = useCallback(() => setLeaving(true), []);

  useEffect(() => {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    continueRef.current?.focus();
    return () => previous?.focus();
  }, []);

  useEffect(() => {
    if (!leaving) return;
    const timer = window.setTimeout(onDone, RECOVERY_EXIT_MS);
    return () => window.clearTimeout(timer);
  }, [leaving, onDone]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") close();
      // Continue is the only control: keep focus inside the dialog.
      if (event.key === "Tab") {
        event.preventDefault();
        continueRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [close]);

  return (
    <div className={`xp-recovery-feedback${leaving ? " is-leaving" : ""}`}>
      <section
        className="xp-recovery-card"
        role="dialog"
        aria-modal="true"
        aria-labelledby="xp-recovery-title"
        aria-describedby="xp-recovery-copy"
      >
        <svg className="xp-recovery-icon" viewBox="0 0 24 24" aria-hidden="true">
          <path d="M12 3l7 3v5c0 4.5-3 8.2-7 10-4-1.8-7-5.5-7-10V6zM9 12l2 2 4-4" />
        </svg>
        <h2 id="xp-recovery-title">{isRehab ? "Rehab complete" : "Session complete"}</h2>
        <p id="xp-recovery-copy" className="xp-recovery-copy">{isRehab ? "Another step towards full capacity." : "Your training has been logged."}</p>
        {amount > 0 ? (
          <div className="xp-recovery-award">
            <p className="xp-recovery-amount">+{amount} XP</p>
            <p className="xp-recovery-award-label">{isRehab ? "Daily rehabilitation completed" : "Training session completed"}</p>
          </div>
        ) : null}
        <button ref={continueRef} type="button" className="xp-recovery-continue" onClick={close} disabled={leaving}>
          Continue
        </button>
      </section>
    </div>
  );
}

"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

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

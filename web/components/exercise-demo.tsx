"use client";

import Image from "next/image";

import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";

import {
  YOUTUBE_NOCOOKIE_HOST,
  demoFullVideoUrl,
  demoSegmentLabel,
  demoThumbnailUrl,
  hasWatchedDemo,
  loadYouTubeIframeApi,
  markDemoWatched,
  subscribeDemoWatched,
  type YouTubePlayer,
} from "@/lib/exercise-demo";
import type { ExerciseMedia } from "@/lib/types";

// ---------------------------------------------------------------------------
// Plan-level media map, relayed to the exercise rows like the rehab label
// policy: Plan Detail mounts it through StructuredPlanRenderer, Today mounts it
// around its standalone SessionCards.
// ---------------------------------------------------------------------------

const ExerciseMediaContext = createContext<Record<string, ExerciseMedia> | null>(null);

export function ExerciseMediaProvider({
  media,
  children,
}: {
  media?: Record<string, ExerciseMedia> | null;
  children: ReactNode;
}) {
  return <ExerciseMediaContext.Provider value={media ?? null}>{children}</ExerciseMediaContext.Provider>;
}

/** Response-map prefix for blocks resolved on canonical identity (server: EXERCISE_KEY_MEDIA_PREFIX). */
export const EXERCISE_KEY_MEDIA_PREFIX = "exercise:";

/**
 * The block's demo. A block with a canonical `exercise_key` resolves on that
 * identity only, so rewording its display name never loses or swaps its video;
 * a legacy block without one falls back to its display name.
 */
export function useExerciseMedia(
  displayName: string | null | undefined,
  exerciseKey?: string | null,
): ExerciseMedia | null {
  const map = useContext(ExerciseMediaContext);
  if (!map) return null;
  const key = exerciseKey?.trim();
  const media = key ? map[`${EXERCISE_KEY_MEDIA_PREFIX}${key}`] : displayName ? map[displayName] : undefined;
  return media && media.provider === "youtube" && typeof media.video_id === "string"
    && /^[A-Za-z0-9_-]{11}$/.test(media.video_id) ? media : null;
}

const rehabImageFrames: Readonly<Record<string, readonly [string, string?]>> = {
  "hip-impingement-90-90-hip-switches": [
    "Lying on the back with the pelvis supported, knees bent and feet resting on the mat.",
    "The affected knee falls slightly outward while the foot and pelvis remain supported.",
  ],
  "achilles-unspecified-isometric-toe-presses-against-wall": [
    "Sitting on the floor with legs extended, arms braced behind and toes pressing into the wall without ankle movement.",
  ],
  "elbow-unspecified-pronation-supination-with-dowel": [
    "Seated with the elbow bent at the side, palm turned slightly up and the other hand supporting the lightweight dowel.",
    "The palm turns slightly down with the elbow still at the side and the other hand still supporting the dowel.",
  ],
  "groin-strain-supine-ball-squeeze": [
    "Lying with knees bent, feet supported and hips down, gently squeezing a soft ball between the knees.",
  ],
  "toe-sprain-toe-off-isometric-presses": [
    "Seated with the foot flat on level ground, gently pressing down through the forefoot without lifting the heel.",
  ],
  "triceps-strain-overhead-band-triceps-extensions": [
    "Standing with the light band held behind the back, upper elbow comfortably overhead and bent.",
    "The upper elbow straightens partway while the lower hand keeps the light band setup fixed.",
  ],
  "ankle-impingement-seated-light-band-press": [
    "Sitting with the working leg supported, ankle neutral and light band looped around the forefoot.",
    "The supported foot points slightly into the band.",
  ],
};

export function hasRehabImageDemo(exerciseKey?: string | null): boolean {
  return Boolean(exerciseKey && Object.hasOwn(rehabImageFrames, exerciseKey));
}

export function RehabImageDemo({ exerciseKey }: { exerciseKey?: string | null }) {
  if (!exerciseKey || !hasRehabImageDemo(exerciseKey)) return null;
  return <RehabImageFrames key={exerciseKey} exerciseKey={exerciseKey} frames={rehabImageFrames[exerciseKey]} />;
}

const REDUCED_MOTION = "(prefers-reduced-motion: reduce)";

function subscribeReducedMotion(onChange: () => void) {
  const preference = window.matchMedia(REDUCED_MOTION);
  preference.addEventListener("change", onChange);
  return () => preference.removeEventListener("change", onChange);
}

function RehabImageFrames({ exerciseKey, frames }: { exerciseKey: string; frames: readonly [string, string?] }) {
  const [finish, setFinish] = useState(false);
  const [playOverride, setPlayOverride] = useState<boolean | null>(null);
  const dynamic = Boolean(frames[1]);
  const reducedMotion = useSyncExternalStore(
    subscribeReducedMotion, () => window.matchMedia(REDUCED_MOTION).matches, () => true,
  );
  const playing = dynamic && (playOverride ?? !reducedMotion);
  useEffect(() => {
    if (!playing) return;
    const timer = window.setInterval(() => setFinish(current => !current), 2000);
    return () => window.clearInterval(timer);
  }, [playing]);

  return <div className="ex-demo" aria-label="Illustrated exercise demonstration">
    <div className="ex-demo-frame rehab-image-frame">
      <Image unoptimized fill sizes="(max-width: 600px) 100vw, 600px"
        src={`/rehab-demos/${exerciseKey}-${finish ? 2 : 1}.webp`}
        alt={(finish ? frames[1] : frames[0]) ?? frames[0]} />
    </div>
    {dynamic ? <div className="rehab-image-controls">
      <span>{finish ? "Finish position" : "Start position"}</span>
      <button type="button" className="ghost-button" onClick={() => setPlayOverride(!playing)}>
        {playing ? "Pause demo" : "Play demo"}
      </button>
      <button type="button" className="ghost-button" onClick={() => { setPlayOverride(false); setFinish(current => !current); }}>
        {finish ? "Show start" : "Show finish"}
      </button>
    </div> : null}
  </div>;
}

// ---------------------------------------------------------------------------
// Demo player
// ---------------------------------------------------------------------------

type DemoMode = "facade" | "loading" | "playing" | "paused" | "error";

/** How often the loop guard checks the playhead against the segment end. */
const LOOP_POLL_MS = 250;

export function ExerciseDemo({
  media,
  exerciseName,
  leadCue,
  onLeadCuePinnedChange,
  preview = false,
  guidanceAbove = false,
  presentation = "exercise",
}: {
  media: ExerciseMedia;
  exerciseName: string;
  guidanceAbove?: boolean;
  /** First coaching cue, pinned under the video while the demo leads the row. */
  leadCue?: string | null;
  /** Tells the row whether the lead cue is shown here, so the cue list below
   * does not print it twice. */
  onLeadCuePinnedChange?: (pinned: boolean) => void;
  /** Clip selection always shows the current portion, even on a watched video. */
  preview?: boolean;
  presentation?: "exercise" | "tactical-watch";
}) {
  const tacticalWatch = presentation === "tactical-watch";
  const [mode, setMode] = useState<DemoMode>("facade");
  // Server snapshot is "not watched", so SSR and hydration agree; the client
  // then reads this device's memory.
  const watched = useSyncExternalStore(
    subscribeDemoWatched,
    () => hasWatchedDemo(media.video_id),
    () => false,
  );
  const [slow, setSlow] = useState(false);
  const [muted, setMuted] = useState(!tacticalWatch);
  const [thumbFailed, setThumbFailed] = useState(false);
  // iPhone Safari cannot fullscreen an iframe, so the control only shows
  // where the browser supports it.
  const [canFullscreen] = useState(
    () => typeof document !== "undefined" && document.fullscreenEnabled === true,
  );
  const mountRef = useRef<HTMLDivElement | null>(null);
  const playerRef = useRef<YouTubePlayer | null>(null);
  const loopTimerRef = useRef<number | null>(null);
  // PLAYING fires again on every loop restart; record the watch once.
  const watchRecordedRef = useRef(false);

  const start = Math.max(0, Math.floor(media.start_s || 0));
  const end = media.end_s != null && media.end_s > start ? Math.floor(media.end_s) : null;
  const segment = demoSegmentLabel(media);
  const isCoach = media.source === "coach";
  const channel = media.channel_title?.trim() || null;
  // Only an explicit "portrait" changes the frame: null, undefined and
  // "landscape" all render the existing 16:9 layout untouched.
  const portrait = media.orientation === "portrait";
  const playerActive = mode === "loading" || mode === "playing" || mode === "paused";
  const compact = !preview && watched && mode === "facade";
  const pinLeadCue = Boolean(leadCue) && !compact && mode !== "error";

  useEffect(() => {
    onLeadCuePinnedChange?.(pinLeadCue);
  }, [onLeadCuePinnedChange, pinLeadCue]);

  useEffect(() => {
    if (!playerActive || playerRef.current || !mountRef.current) return;
    let cancelled = false;
    const host = mountRef.current;

    loadYouTubeIframeApi()
      .then((YT) => {
        if (cancelled) return;
        const target = document.createElement("div");
        host.replaceChildren(target);
        playerRef.current = new YT.Player(target, {
          host: YOUTUBE_NOCOOKIE_HOST,
          videoId: media.video_id,
          width: "100%",
          height: "100%",
          playerVars: {
            // Keep exercise demos eligible for muted autoplay. Tactical Watch
            // starts with sound once the player is ready.
            ...(tacticalWatch ? {} : { autoplay: 1, mute: 1 }),
            playsinline: 1,
            controls: 0,
            // Keyboard shortcuts and fullscreen stay enabled; only the control
            // bar is swapped for the row's own controls below the frame.
            fs: 1,
            rel: 0,
            iv_load_policy: 3,
            start,
            ...(end != null ? { end } : {}),
          },
          events: {
            onReady: (event) => {
              if (cancelled) return;
              if (tacticalWatch) event.target.unMute();
              event.target.playVideo();
            },
            onAutoplayBlocked: () => {
              if (!cancelled && tacticalWatch) setMode("paused");
            },
            onStateChange: (event) => {
              if (cancelled) return;
              if (event.data === YT.PlayerState.PLAYING) {
                setMode("playing");
                if (!tacticalWatch && !watchRecordedRef.current) {
                  watchRecordedRef.current = true;
                  markDemoWatched(media.video_id);
                }
              } else if (event.data === YT.PlayerState.PAUSED) {
                setMode("paused");
              } else if (event.data === YT.PlayerState.ENDED) {
                // Loop the segment rather than falling through to YouTube's
                // end screen of unrelated videos.
                event.target.seekTo(start, true);
                event.target.playVideo();
              }
            },
            onError: () => {
              if (cancelled) return;
              // The error state drops the frame, so release the player now
              // rather than when the row collapses.
              try {
                playerRef.current?.destroy();
              } catch {
                // Already torn down.
              }
              playerRef.current = null;
              setMode("error");
            },
          },
        });
      })
      .catch(() => {
        if (!cancelled) setMode("error");
      });

    return () => {
      cancelled = true;
    };
  }, [end, media.video_id, playerActive, start, tacticalWatch]);

  // Segment loop guard: `end` only fires ENDED on the first pass, and a seek
  // (Replay) can clear it, so the playhead is also checked while playing.
  useEffect(() => {
    if (mode !== "playing" || end == null) return;
    loopTimerRef.current = window.setInterval(() => {
      const player = playerRef.current;
      if (player && player.getCurrentTime() >= end - 0.15) {
        player.seekTo(start, true);
      }
    }, LOOP_POLL_MS);
    return () => {
      if (loopTimerRef.current != null) window.clearInterval(loopTimerRef.current);
      loopTimerRef.current = null;
    };
  }, [end, mode, start]);

  // Collapsing the row unmounts the demo: stop and release the player.
  useEffect(
    () => () => {
      try {
        playerRef.current?.destroy();
      } catch {
        // The frame may already be gone (error state removed it).
      }
      playerRef.current = null;
    },
    [],
  );

  const replay = () => {
    const player = playerRef.current;
    if (!player) return;
    player.seekTo(start, true);
    player.playVideo();
  };

  const togglePlay = () => {
    const player = playerRef.current;
    if (!player) return;
    if (mode === "playing") player.pauseVideo();
    else player.playVideo();
  };

  const toggleSlow = () => {
    const next = !slow;
    playerRef.current?.setPlaybackRate(next ? 0.5 : 1);
    setSlow(next);
  };

  const enterFullscreen = () => {
    const frame = mountRef.current?.querySelector("iframe");
    frame?.requestFullscreen?.().catch(() => {
      // Refused (no user activation, or the browser blocks it): stay inline.
    });
  };

  const toggleSound = () => {
    const player = playerRef.current;
    if (!player) return;
    if (muted) player.unMute();
    else player.mute();
    setMuted(!muted);
  };

  if (mode === "error") {
    return (
      <div className="ex-demo-unavailable" role="status">
        <span>{tacticalWatch ? "Video unavailable. You can still read the lesson below."
          : guidanceAbove ? "Video unavailable here. Follow the instructions above." : "Video unavailable here. Use the cues below."}</span>
        <a href={demoFullVideoUrl(media)} target="_blank" rel="noopener noreferrer">
          Watch on YouTube
        </a>
      </div>
    );
  }

  if (compact) {
    return (
      <button
        type="button"
        className="ex-demo-replay-strip"
        onClick={() => setMode("loading")}
        aria-label={`Replay ${exerciseName} demo`}
      >
        <span className="ex-demo-replay-thumb" aria-hidden="true">
          {thumbFailed ? null : (
            // eslint-disable-next-line @next/next/no-img-element -- remote YouTube thumbnail, not a local asset
            <img src={demoThumbnailUrl(media.video_id, "mq")} alt="" loading="lazy" onError={() => setThumbFailed(true)} />
          )}
          <span className="ex-demo-play-glyph ex-demo-play-glyph-sm" />
        </span>
        <span className="ex-demo-replay-label">Replay demo</span>
        <span className="ex-demo-replay-meta">Watched</span>
      </button>
    );
  }

  return (
    <div className="ex-demo" data-mode={mode} data-orientation={portrait ? "portrait" : undefined}>
      <div className="ex-demo-frame">
        {playerActive ? (
          <div ref={mountRef} className="ex-demo-player" />
        ) : (
          <button
            type="button"
            className="ex-demo-facade"
            onClick={() => setMode("loading")}
            aria-label={tacticalWatch ? "Watch key moment" : `Play ${exerciseName} demo`}
          >
            {thumbFailed ? null : (
              // eslint-disable-next-line @next/next/no-img-element -- remote YouTube thumbnail, not a local asset
              <img
                src={demoThumbnailUrl(media.video_id)}
                alt=""
                loading="lazy"
                className="ex-demo-thumb"
                onError={() => setThumbFailed(true)}
              />
            )}
            <span className="ex-demo-play-glyph" aria-hidden="true" />
          </button>
        )}
      </div>

      {/* Nothing is drawn over the frame: labels and attribution sit under
          it, and the full video is one tap away before and during playback. */}
      {tacticalWatch ? (
        <div className="ex-demo-caption">
          <strong>Watch key moment</strong>
          {segment && <span className="ex-demo-meta">{segment}</span>}
          <a className="ex-demo-external" href={demoFullVideoUrl(media)} target="_blank" rel="noopener noreferrer">
            Watch on YouTube
          </a>
        </div>
      ) : <div className="ex-demo-caption">
        {isCoach ? <span className="ex-demo-badge">Coach demo</span> : null}
        <span className="ex-demo-meta">
          {["Demo", segment, channel].filter(Boolean).join(" · ")}
        </span>
        <a className="ex-demo-external" href={demoFullVideoUrl(media)} target="_blank" rel="noopener noreferrer">
          Watch on YouTube
        </a>
      </div>}

      {playerActive ? (
        <div className="ex-demo-controls" role="group" aria-label="Demo controls">
          <button type="button" className="ex-demo-control" onClick={togglePlay} disabled={mode === "loading"}>
            {mode === "playing" ? "Pause" : "Play"}
          </button>
          <button type="button" className="ex-demo-control" onClick={replay} disabled={mode === "loading"}>
            Replay
          </button>
          <button
            type="button"
            className="ex-demo-control"
            onClick={toggleSlow}
            aria-pressed={slow}
            disabled={mode === "loading"}
          >
            0.5×
          </button>
          <button
            type="button"
            className="ex-demo-control"
            onClick={toggleSound}
            aria-pressed={!muted}
            disabled={mode === "loading"}
          >
            {muted ? "Sound off" : "Sound on"}
          </button>
          {canFullscreen ? (
            <button type="button" className="ex-demo-control" onClick={enterFullscreen} disabled={mode === "loading"}>
              Full screen
            </button>
          ) : null}
        </div>
      ) : null}

      {pinLeadCue ? (
        <p className="ex-demo-lead-cue">
          <span className="sp-stat-label">Key cue</span>
          {leadCue}
        </p>
      ) : null}
    </div>
  );
}

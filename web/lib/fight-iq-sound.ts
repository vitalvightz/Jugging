// Fight IQ sound: synthesised with Web Audio (no files to load), short and
// punchy like a hit landing. Audio never delays or blocks the result.

import { unlockAudioContext } from "@/lib/session-timer/audio";

let context: AudioContext | null = null;
let master: GainNode | undefined;

async function audio(): Promise<{ ctx: AudioContext; out: GainNode } | null> {
  try {
    // The timer's iOS/WebKit unlock: runs synchronously within the tap.
    context = unlockAudioContext(context);
    if (!context) return null;
    if (!master) {
      // A compressor keeps the layered hits loud but never harsh or clipped.
      const squash = context.createDynamicsCompressor();
      squash.threshold.value = -18;
      squash.ratio.value = 6;
      master = context.createGain();
      master.gain.value = 0.9;
      master.connect(squash).connect(context.destination);
    }
    if (context.state === "suspended") await context.resume();
    return { ctx: context, out: master };
  } catch { return null; }
}

function tone(ctx: AudioContext, out: AudioNode, { at, hz, to, type = "sine", peak, attack = 0.005, length }: {
  at: number; hz: number; to?: number; type?: OscillatorType; peak: number; attack?: number; length: number;
}) {
  const osc = ctx.createOscillator();
  const gain = ctx.createGain();
  osc.type = type;
  osc.frequency.value = hz;
  osc.frequency.setValueAtTime(hz, at);
  if (to) osc.frequency.exponentialRampToValueAtTime(to, at + length);
  gain.gain.setValueAtTime(0.0001, at);
  gain.gain.exponentialRampToValueAtTime(peak, at + attack);
  gain.gain.exponentialRampToValueAtTime(0.0001, at + length);
  osc.connect(gain).connect(out);
  osc.onended = () => { osc.disconnect(); gain.disconnect(); };
  osc.start(at);
  osc.stop(at + length + 0.02);
}

/** A short filtered noise burst: the "pad" of a punch landing. */
function hit(ctx: AudioContext, out: AudioNode, { at, hz, q = 1.2, peak, length }: {
  at: number; hz: number; q?: number; peak: number; length: number;
}) {
  const frames = Math.max(1, Math.floor(ctx.sampleRate * length));
  const buffer = ctx.createBuffer(1, frames, ctx.sampleRate);
  const data = buffer.getChannelData(0);
  for (let i = 0; i < frames; i++) data[i] = (Math.random() * 2 - 1) * (1 - i / frames) ** 2;
  const source = ctx.createBufferSource();
  const filter = ctx.createBiquadFilter();
  const gain = ctx.createGain();
  source.buffer = buffer;
  filter.type = "bandpass";
  filter.frequency.value = hz;
  filter.Q.value = q;
  gain.gain.value = peak;
  source.connect(filter).connect(gain).connect(out);
  source.onended = () => { source.disconnect(); filter.disconnect(); gain.disconnect(); };
  source.start(at);
}

/** Correct: a crisp hit and a bright rising two-note call. Wrong: a dull body
 * thud and a falling low note, clearly different without being a buzzer. */
export async function playAnswer(correct: boolean) {
  const sound = await audio();
  if (!sound) return;
  const { ctx, out } = sound;
  const at = ctx.currentTime + 0.01;
  if (correct) {
    hit(ctx, out, { at, hz: 2400, peak: 0.5, length: 0.05 });
    tone(ctx, out, { at, hz: 150, to: 60, peak: 0.35, length: 0.12 });
    tone(ctx, out, { at: at + 0.04, hz: 659.25, type: "triangle", peak: 0.22, length: 0.14 });
    tone(ctx, out, { at: at + 0.13, hz: 987.77, type: "triangle", peak: 0.24, length: 0.32 });
    tone(ctx, out, { at: at + 0.13, hz: 1975.5, peak: 0.05, length: 0.4 });
  } else {
    hit(ctx, out, { at, hz: 500, q: 0.8, peak: 0.55, length: 0.09 });
    tone(ctx, out, { at, hz: 120, to: 45, peak: 0.5, length: 0.22 });
    tone(ctx, out, { at: at + 0.08, hz: 220, to: 185, type: "sawtooth", peak: 0.05, length: 0.26 });
  }
}

/** The heartbeat while a question waits: calm at first, quickening the longer
 * the athlete takes, capped so it builds pressure without turning frantic. */
export function heartbeatBpm(elapsedMs: number): number {
  return Math.min(112, 68 + Math.max(0, elapsedMs) / 1000 * 2);
}

/** Unlock Fight IQ audio from a tap that leads into a question, so the
 * heartbeat (started from a timer, not a tap) can play. Call before any await. */
export function unlockFightIQAudio() {
  try { context = unlockAudioContext(context); } catch { /* audio is best effort */ }
}

/** One heartbeat: a low "lub" then a softer "dub", a little harder as it
 * quickens. `live` is checked once audio is ready, so a beat that waited on an
 * unlock never lands after lock-in, sound off or backgrounding. */
export async function playHeartbeat(bpm: number, live: () => boolean) {
  const sound = await audio();
  if (!sound || !live()) return;
  const { ctx, out } = sound;
  const at = ctx.currentTime + 0.01;
  const strain = Math.min(1, Math.max(0, (bpm - 68) / 44));
  const peak = 0.32 + strain * 0.18;
  tone(ctx, out, { at, hz: 62, to: 42, peak, attack: 0.008, length: 0.16 });
  tone(ctx, out, { at: at + 0.15, hz: 56, to: 40, peak: peak * 0.7, attack: 0.008, length: 0.14 });
}

/** Picking an option before it is locked in: a short, quiet tick. */
export async function playPick() {
  const sound = await audio();
  if (!sound) return;
  const { ctx, out } = sound;
  const at = ctx.currentTime + 0.005;
  tone(ctx, out, { at, hz: 1600, to: 1200, type: "triangle", peak: 0.06, attack: 0.002, length: 0.04 });
}

/** The end of a set: a bell-like run up to a held chord. A strong set climbs
 * higher and rings longer; a rough one stays short and low-key. */
export async function playSetComplete(accuracy: number) {
  const sound = await audio();
  if (!sound) return;
  const { ctx, out } = sound;
  const at = ctx.currentTime + 0.02;
  const strong = accuracy >= 0.6;
  hit(ctx, out, { at, hz: 1800, peak: 0.45, length: 0.06 });
  tone(ctx, out, { at, hz: 140, to: 50, peak: 0.4, length: 0.2 });
  const run = strong ? [523.25, 659.25, 783.99, 1046.5] : [392, 523.25];
  run.forEach((hz, index) => {
    tone(ctx, out, { at: at + 0.09 * (index + 1), hz, type: "triangle", peak: 0.18, length: 0.25 });
  });
  const hold = at + 0.09 * (run.length + 1);
  for (const hz of strong ? [523.25, 659.25, 783.99, 1046.5] : [392, 523.25]) {
    tone(ctx, out, { at: hold, hz, type: "triangle", peak: 0.09, attack: 0.02, length: strong ? 1.1 : 0.5 });
    tone(ctx, out, { at: hold, hz: hz * 2, peak: 0.02, attack: 0.02, length: strong ? 0.9 : 0.4 });
  }
}

const SOUND_KEY = "unlxck:fight-iq:sound";
// The choice made this session, so it holds even when storage is unavailable.
let chosen: boolean | null = null;
const listeners = new Set<() => void>();

export function soundOn(): boolean {
  if (chosen !== null) return chosen;
  try { return localStorage.getItem(SOUND_KEY) !== "off"; } catch { return true; }
}

export function setSoundOn(on: boolean) {
  chosen = on;
  try { localStorage.setItem(SOUND_KEY, on ? "on" : "off"); } catch { /* kept in memory above */ }
  listeners.forEach(listener => listener());
}

/** For useSyncExternalStore: the server renders "on", the client reads the
 * saved choice after hydration, so the two never disagree. */
export function subscribeSound(listener: () => void): () => void {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

export type PreviewSide = "sender" | "recipient";
export type PreviewBrand = "velocity" | "unlxck";
export type PreviewMessage = { id: string; side: PreviewSide; body: string; date: string; time: string };
export type PreviewTemplate = {
  brand: PreviewBrand;
  sender: string;
  recipient: string;
  messages: PreviewMessage[];
};

export const MAX_PREVIEW_MESSAGES = 50;
export const PREVIEW_SEED: PreviewTemplate = {
  brand: "velocity",
  sender: "Velocity Dispatch",
  recipient: "Example Customer",
  messages: [
    { id: "sample-1", side: "sender", body: "Hi, is the loading bay open for collection?", date: "2026-01-15", time: "09:10" },
    { id: "sample-2", side: "recipient", body: "Yes, use the entrance on the left.", date: "2026-01-15", time: "09:12" },
  ],
};

export function previewStorageKey(userId: string) {
  return "unlxck:admin:chat-preview:v1:" + userId;
}

export function previewDateLabel(date: string) {
  return new Intl.DateTimeFormat("en-GB", {
    day: "numeric", month: "short", year: "numeric", timeZone: "UTC",
  }).format(new Date(date + "T12:00:00Z"));
}

function validDate(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith("0000")) return false;
  const date = new Date(value + "T12:00:00Z");
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value;
}

function shortText(value: unknown, limit: number): value is string {
  return typeof value === "string" && value.trim().length > 0 && value.length <= limit;
}

export function readPreviewTemplate(raw: string | null): PreviewTemplate | null {
  if (!raw || raw.length > 700_000) return null;
  try {
    const t = JSON.parse(raw) as PreviewTemplate | null;
    if (!t || (t.brand !== "velocity" && t.brand !== "unlxck") ||
      !shortText(t.sender, 80) || !shortText(t.recipient, 80) ||
      !Array.isArray(t.messages) || t.messages.length > MAX_PREVIEW_MESSAGES) return null;
    const ids = new Set<string>();
    for (const m of t.messages) {
      if (!m || !shortText(m.id, 80) || ids.has(m.id) ||
        (m.side !== "sender" && m.side !== "recipient") || !shortText(m.body, 2000) ||
        typeof m.date !== "string" || !validDate(m.date) ||
        typeof m.time !== "string" || !/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(m.time)) return null;
      ids.add(m.id);
    }
    return {
      brand: t.brand, sender: t.sender.trim(), recipient: t.recipient.trim(),
      messages: t.messages.map(({ id, side, body, date, time }) => ({ id, side, body: body.trim(), date, time })),
    };
  } catch {
    return null;
  }
}

export type DemoThread = { id: string; template: PreviewTemplate };
export type DemoWorkspace = { selectedId: string; threads: DemoThread[] };
export const MAX_DEMO_THREADS = 20;

export function demoStorageKey(userId: string) {
  return "unlxck:admin:chat-view:v2:" + userId;
}

export function demoWorkspaceFromLegacy(raw: string | null): DemoWorkspace {
  return { selectedId: "first", threads: [{ id: "first", template: readPreviewTemplate(raw) ?? PREVIEW_SEED }] };
}

export function readDemoWorkspace(raw: string | null): DemoWorkspace | null {
  if (!raw || raw.length > 4_000_000) return null;
  try {
    const value = JSON.parse(raw) as DemoWorkspace;
    if (!value || !Array.isArray(value.threads) || !value.threads.length ||
      value.threads.length > MAX_DEMO_THREADS || typeof value.selectedId !== "string") return null;
    const ids = new Set<string>();
    const threads: DemoThread[] = [];
    for (const entry of value.threads) {
      if (!entry || !shortText(entry.id, 80) || ids.has(entry.id)) return null;
      const template = readPreviewTemplate(JSON.stringify(entry.template));
      if (!template) return null;
      ids.add(entry.id);
      threads.push({ id: entry.id, template });
    }
    return ids.has(value.selectedId) ? { selectedId: value.selectedId, threads } : null;
  } catch {
    return null;
  }
}

export function demoMessageOrder(a: PreviewMessage, b: PreviewMessage) {
  return (a.date + a.time).localeCompare(b.date + b.time);
}

export function demoLocalDateTime(now: Date) {
  const part = (n: number) => String(n).padStart(2, "0");
  return {
    date: [now.getFullYear(), part(now.getMonth() + 1), part(now.getDate())].join("-"),
    time: [part(now.getHours()), part(now.getMinutes())].join(":"),
  };
}

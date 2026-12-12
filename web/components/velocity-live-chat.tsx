"use client";

import { Fragment, useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useAppSession } from "@/components/auth-provider";
import { previewDateLabel } from "@/lib/chat-preview";
import { velocityRpc } from "@/lib/velocity-chat";
import { isSafeAvatarImageUrl } from "@/lib/avatar-image-url";
import chat from "./coach-chat.module.css";
import styles from "./velocity-chat-preview.module.css";
import live from "./velocity-live-chat.module.css";

type Message = { id: number; body: string; mine: boolean; sent_at: string };
type Thread = { can_customize: boolean; contact_name: string; contact_avatar: string | null;
  other_read_through: number; messages: Message[] };
type Appearance = { name?: string; own?: string; avatar?: string };

export function VelocityLiveChat() {
  const { session } = useAppSession();
  if (!session?.user_id) return null;
  return <Conversation key={session.user_id} userId={session.user_id} token={session.access_token} />;
}

function messageDay(timestamp: string) {
  const d = new Date(timestamp);
  const two = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`;
}

function ChatAvatar({ src, name }: { src: string | null; name: string }) {
  const [failed, setFailed] = useState(false);
  return (
    <div className={`${chat.avatar} ${chat.avatarSmall} ${styles.avatar}`} aria-hidden="true">
      {src && !failed ? (
        // eslint-disable-next-line @next/next/no-img-element -- profile URL or the admin's browser-local image
        <img src={src} alt="" onError={() => setFailed(true)} />
      ) : name.trim().split(/\s+/).slice(0, 2).map(word => word[0]).join("").toUpperCase()}
    </div>
  );
}

function readAppearance(key: string): Appearance {
  try {
    const value = JSON.parse(window.localStorage.getItem(key) ?? "{}") as Appearance;
    return {
      name: typeof value?.name === "string" ? value.name.slice(0, 80) : undefined,
      own: typeof value?.own === "string" ? value.own.slice(0, 80) : undefined,
      avatar: typeof value?.avatar === "string" && value.avatar.length <= 1_000_000 &&
        /^data:image\/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+$/.test(value.avatar) ? value.avatar : undefined,
    };
  } catch { return {}; }
}

function Conversation({ userId, token }: { userId: string; token: string }) {
  const key = "unlxck:velocity:appearance:v1:" + userId;
  const [appearance, setAppearance] = useState<Appearance>(() => readAppearance(key));
  const [pendingAppearance, setPendingAppearance] = useState<Appearance | null>(null);
  const [thread, setThread] = useState<Thread | null | undefined>();
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [sendError, setSendError] = useState("");
  const [appearanceError, setAppearanceError] = useState("");
  const inFlight = useRef(false);
  const sendInFlight = useRef(false);
  const sendAttempt = useRef<{ id: string; body: string } | null>(null);
  const scrollbox = useRef<HTMLDivElement>(null);
  const editor = useRef<HTMLTextAreaElement>(null);
  const pinned = useRef(true);
  const marked = useRef(0);

  const refresh = useCallback(async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    try {
      const { data, error } = await velocityRpc(token, "velocity_chat_thread", {});
      if (error) {
        setLoadError(error.code === "PGRST202" ? "Velocity chat is not set up yet." : "Could not load messages. Try again.");
      } else {
        setThread(data as Thread | null);
        setLoadError("");
      }
    } catch { setLoadError("Could not load messages. Try again."); }
    finally { inFlight.current = false; }
  }, [token]);

  useEffect(() => {
    const tick = () => { if (document.visibilityState === "visible") void refresh(); };
    const first = window.setTimeout(tick, 0);
    const timer = window.setInterval(tick, 5000);
    document.addEventListener("visibilitychange", tick);
    return () => {
      window.clearTimeout(first);
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", tick);
    };
  }, [refresh]);

  const lastId = thread?.messages.at(-1)?.id;
  useEffect(() => {
    if (pinned.current && scrollbox.current) scrollbox.current.scrollTop = scrollbox.current.scrollHeight;
  }, [lastId]);

  useEffect(() => {
    const root = scrollbox.current;
    if (!root || !lastId) return;
    const visible = new Set<number>();
    let looking = false;
    const acknowledge = async () => {
      if (looking || document.visibilityState !== "visible" || !document.hasFocus()) return;
      const newest = Math.max(0, ...visible);
      if (newest <= marked.current) return;
      looking = true;
      try {
        const { data } = await velocityRpc(token, "velocity_chat_seen", { p_message_id: newest });
        if (data === true) marked.current = Math.max(marked.current, newest);
      } finally { looking = false; }
    };
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        const id = Number((entry.target as HTMLElement).dataset.incoming);
        if (entry.isIntersecting) visible.add(id); else visible.delete(id);
      }
      void acknowledge().catch(() => undefined);
    }, { root, threshold: 0.1 });
    root.querySelectorAll("[data-incoming]").forEach(node => observer.observe(node));
    const onFocus = () => { void acknowledge().catch(() => undefined); };
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onFocus);
    return () => {
      observer.disconnect();
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onFocus);
    };
  }, [lastId, token]);

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body = draft.trim();
    if (!thread || !body || sendInFlight.current) return;
    sendInFlight.current = true;
    setSending(true);
    setSendError("");
    if (sendAttempt.current?.body !== body) sendAttempt.current = { id: crypto.randomUUID(), body };
    try {
      const { data, error } = await velocityRpc(token, "velocity_chat_post", {
        p_body: body, p_client_id: sendAttempt.current.id,
      });
      if (error || data !== true) {
        setSendError(error?.code === "PT429" ? "Too many messages. Wait a minute and retry." : "Could not confirm the send. Retry safely.");
        return;
      }
      sendAttempt.current = null;
      pinned.current = true;
      setDraft("");
      await refresh();
    } catch { setSendError("Could not confirm the send. Retry safely."); }
    finally { sendInFlight.current = false; setSending(false); requestAnimationFrame(() => editor.current?.focus()); }
  }

  function saveAppearance(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!pendingAppearance || !thread?.can_customize) return;
    const next = { ...pendingAppearance, name: pendingAppearance.name?.trim(), own: pendingAppearance.own?.trim() };
    try {
      window.localStorage.setItem(key, JSON.stringify(next));
      setAppearance(next);
      setPendingAppearance(null);
      setAppearanceError("");
    } catch { setAppearanceError("Couldn’t save the display settings in this browser."); }
  }

  const overrides = thread?.can_customize ? appearance : {};
  const name = overrides.name || thread?.contact_name || "Velocity";
  const avatar = overrides.avatar || (isSafeAvatarImageUrl(thread?.contact_avatar ?? null) ? thread!.contact_avatar : null);
  const dateTime = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit" });

  return (
    <section className={styles.workspace} aria-label="Velocity Live">
      <section className={`${styles.preview} ${live.conversation}`} data-brand="velocity" aria-label="Velocity conversation">
        <div className={styles.brandBar}><strong>Velocity Logistics</strong><span>Live</span></div>
        {loadError ? (
          <div className={live.notice} role="alert">{loadError} <button type="button" onClick={() => void refresh()}>Retry</button></div>
        ) : thread === undefined ? <p className={live.notice} role="status">Opening chat…</p>
          : thread === null ? <p className={live.notice}>No Velocity conversation is linked to this account.</p> : null}
        {thread ? <>
          <header className={chat.threadHeader}>
            <ChatAvatar key={avatar} src={avatar} name={name} />
            <div className={`${chat.threadTitle} ${styles.threadTitle}`}>
              <h2>{name}</h2>
              {overrides.own ? <small>Your display name: {overrides.own}</small> : null}
            </div>
            {thread.can_customize ? <button className="secondary-button" type="button" onClick={() => {
              setAppearanceError("");
              setPendingAppearance(pendingAppearance ? null : appearance);
            }}>Edit display</button> : null}
          </header>
          {pendingAppearance && thread.can_customize ? (
            <form className={live.displayForm} aria-label="Display settings" onSubmit={saveAppearance}>
              <label>Contact display name<input maxLength={80} value={pendingAppearance.name ?? ""} placeholder={thread.contact_name}
                onChange={e => setPendingAppearance({ ...pendingAppearance, name: e.target.value })} /></label>
              <label>Your display name<input maxLength={80} value={pendingAppearance.own ?? ""}
                onChange={e => setPendingAppearance({ ...pendingAppearance, own: e.target.value })} /></label>
              <label>Contact photo<input type="file" accept="image/png,image/jpeg,image/webp" onChange={e => {
                const f = e.target.files?.[0];
                if (!f) return;
                if (!["image/png", "image/jpeg", "image/webp"].includes(f.type) || f.size > 700_000) {
                  setAppearanceError("Choose a PNG, JPEG or WebP under 700 KB."); return;
                }
                const fileReader = new FileReader();
                fileReader.onload = () => {
                  const value = fileReader.result;
                  if (typeof value === "string") {
                    setPendingAppearance(current => current ? { ...current, avatar: value } : current);
                    setAppearanceError("");
                  }
                };
                fileReader.onerror = () => setAppearanceError("Couldn’t open that photo.");
                fileReader.readAsDataURL(f);
              }} /></label>
              <div className={styles.toolbar}>
                <button className="secondary-button" type="submit">Save display</button>
                <button className="secondary-button" type="button" onClick={() => setPendingAppearance({ ...pendingAppearance, avatar: undefined })}>Use account photo</button>
                <button className="secondary-button" type="button" onClick={() => setPendingAppearance(null)}>Cancel</button>
              </div>
              <small>Display changes only affect your browser.</small>
              {appearanceError ? <p role="alert">{appearanceError}</p> : null}
            </form>
          ) : null}
          <div className={chat.messages} role="region" aria-label="Messages" tabIndex={0} ref={scrollbox}
            onScroll={e => { const el = e.currentTarget; pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60; }}>
            {!thread.messages.length ? <p className={live.notice}>No messages yet.</p> : null}
            {thread.messages.map((m, i) => {
              const previous = thread.messages[i - 1];
              const day = messageDay(m.sent_at);
              return <Fragment key={m.id}>
                {(!previous || messageDay(previous.sent_at) !== day) ? <p className={chat.day}><span>{previewDateLabel(day)}</span></p> : null}
                <article className={`${chat.message} ${m.mine ? chat.mine : chat.theirs} ${live.entry}`} data-incoming={!m.mine ? m.id : undefined}>
                  <div className={chat.bubble}>
                    <span className={chat.body}>{m.body}</span>
                    <time className={chat.meta} dateTime={m.sent_at}>{dateTime.format(new Date(m.sent_at))}
                      {m.mine ? (thread.other_read_through >= m.id ? " · Read" : " · Sent") : ""}
                    </time>
                  </div>
                </article>
              </Fragment>;
            })}
          </div>
          {sendError ? <p className={live.notice} role="alert">{sendError}</p> : null}
          <form className={live.composer} aria-label="Send message" onSubmit={send}>
            <textarea aria-label="Message" ref={editor} rows={2} placeholder="Type a message…" maxLength={2000}
              disabled={sending} value={draft} onChange={e => setDraft(e.target.value)}
              onKeyDown={e => {
                if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault(); e.currentTarget.form?.requestSubmit();
                }
              }} />
            <button type="submit" disabled={sending || !draft.trim()}>{sending ? "Sending…" : "Send"}</button>
          </form>
        </> : null}
      </section>
    </section>
  );
}

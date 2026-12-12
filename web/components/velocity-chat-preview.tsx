"use client";

import Link from "next/link";
import { Fragment, useEffect, useRef, useState, type FormEvent, type Ref } from "react";
import { useAppSession } from "@/components/auth-provider";
import {
  MAX_PREVIEW_MESSAGES, PREVIEW_SEED, previewDateLabel, previewStorageKey, readPreviewTemplate,
  type PreviewBrand, type PreviewMessage, type PreviewSide, type PreviewTemplate,
} from "@/lib/chat-preview";
import chat from "./coach-chat.module.css";
import styles from "./velocity-chat-preview.module.css";

export function VelocityChatPreview() {
  const { session, me, isMeHydrated } = useAppSession();
  const userId = session?.user_id;
  if (!userId || !isMeHydrated || me?.profile.role !== "admin") return null;
  return <Editor key={userId} userId={userId} />;
}

function Editor({ userId }: { userId: string }) {
  const key = previewStorageKey(userId);
  const [saved] = useState(() => {
    try { return readPreviewTemplate(window.localStorage.getItem(key)); }
    catch { return null; }
  });
  const [template, setTemplate] = useState<PreviewTemplate>(saved ?? PREVIEW_SEED);
  const [editing, setEditing] = useState(!saved);
  const [error, setError] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  const fullscreen = useRef<HTMLDialogElement>(null);
  const senderInput = useRef<HTMLInputElement>(null);
  const focusPreview = useRef(false);

  useEffect(() => {
    if (!editing && focusPreview.current) {
      heading.current?.focus();
      focusPreview.current = false;
    }
  }, [editing]);

  useEffect(() => {
    const viewport = window.visualViewport;
    const dialog = fullscreen.current;
    if (!viewport || !dialog) return;
    function resize() {
      if (!viewport || !dialog) return;
      const keyboardOpen = viewport.scale === 1 && viewport.height < window.innerHeight - 100;
      dialog.style.setProperty("--preview-viewport-height", keyboardOpen ? `${viewport.height}px` : "");
      dialog.style.setProperty("--preview-viewport-top", keyboardOpen ? `${viewport.offsetTop}px` : "");
    }
    viewport.addEventListener("resize", resize);
    viewport.addEventListener("scroll", resize);
    return () => {
      viewport.removeEventListener("resize", resize);
      viewport.removeEventListener("scroll", resize);
    };
  }, []);

  function addPreviewLine(body: string) {
    if (template.messages.length >= MAX_PREVIEW_MESSAGES) return;
    const now = new Date();
    const localDate = new Date(now.getTime() - now.getTimezoneOffset() * 60_000);
    const next: PreviewTemplate = {
      ...template,
      messages: [...template.messages, {
        id: crypto.randomUUID(), side: "sender", body,
        date: localDate.toISOString().slice(0, 10), time: now.toTimeString().slice(0, 5),
      }],
    };
    if (!editing) {
      try {
        window.localStorage.setItem(key, JSON.stringify(next));
        setError("");
      } catch {
        setError("The line was added, but this browser couldn’t save it.");
      }
    }
    setTemplate(next);
  }

  function updateMessage(id: string, patch: Partial<PreviewMessage>) {
    setTemplate(current => ({
      ...current, messages: current.messages.map(m => m.id === id ? { ...m, ...patch } : m),
    }));
  }

  function addMessage() {
    setTemplate(current => {
      if (current.messages.length >= MAX_PREVIEW_MESSAGES) return current;
      const previous = current.messages.at(-1);
      const now = new Date();
      const id = crypto.randomUUID();
      return { ...current, messages: [...current.messages, {
        id, side: previous?.side === "sender" ? "recipient" : "sender",
        body: "", date: previous?.date ?? now.toISOString().slice(0, 10),
        time: previous?.time ?? now.toTimeString().slice(0, 5),
      }] };
    });
  }

  function done(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const clean = readPreviewTemplate(JSON.stringify(template));
    if (!clean) {
      setError("Enter both names and a message, date and time for each bubble.");
      return;
    }
    try {
      window.localStorage.setItem(key, JSON.stringify(clean));
      setError("");
    } catch {
      setError("Preview opened, but this browser couldn’t save the template.");
    }
    setTemplate(clean);
    focusPreview.current = true;
    setEditing(false);
  }

  return (
    <section className={styles.workspace}>
      <nav className={styles.toolbar} aria-label="Chat preview tools">
        <Link href="/admin" className="secondary-button">Back to admin</Link>
        <button type="button" className="secondary-button" onClick={() => fullscreen.current?.showModal()}>Full screen</button>
        {!editing ? (
          <button type="button" className="secondary-button" onClick={() => {
            setEditing(true);
            requestAnimationFrame(() => senderInput.current?.focus());
          }}>Edit template</button>
        ) : null}
      </nav>
      {error ? <p role="alert">{error}</p> : null}
      <div className={styles.layout} data-editing={editing}>
        {editing ? (
          <form className={styles.editor} onSubmit={done} aria-label="Edit chat template">
            <h1>Chat template</h1>
            <p className="muted">Saved for this admin in this browser. Nothing is sent.</p>
            <fieldset>
              <legend>Conversation</legend>
              <label>Brand
                <select value={template.brand} onChange={event => {
                  const brand = event.target.value as PreviewBrand;
                  setTemplate(t => ({ ...t, brand }));
                }}>
                  <option value="velocity">Velocity Logistics</option>
                  <option value="unlxck">UNLXCK</option>
                </select>
              </label>
              <label>Your display name
                <input ref={senderInput} required maxLength={80} value={template.sender} onChange={event => {
                  const sender = event.target.value;
                  setTemplate(t => ({ ...t, sender }));
                }} />
              </label>
              <label>Recipient display name
                <input required maxLength={80} value={template.recipient} onChange={event => {
                  const recipient = event.target.value;
                  setTemplate(t => ({ ...t, recipient }));
                }} />
              </label>
            </fieldset>
            {template.messages.map((m, index) => (
              <fieldset key={m.id}>
                <legend>Message {index + 1}</legend>
                <label>From
                  <select value={m.side} onChange={e => updateMessage(m.id, { side: e.target.value as PreviewSide })}>
                    <option value="sender">{template.sender || "You"}</option>
                    <option value="recipient">{template.recipient || "Recipient"}</option>
                  </select>
                </label>
                <label>Message text
                  <textarea rows={2} required maxLength={2000} value={m.body} onChange={e => updateMessage(m.id, { body: e.target.value })} />
                </label>
                <div className={styles.dateFields}>
                  <label>Date<input type="date" required value={m.date} onChange={e => updateMessage(m.id, { date: e.target.value })} /></label>
                  <label>Time<input type="time" required value={m.time} onChange={e => updateMessage(m.id, { time: e.target.value })} /></label>
                </div>
                <button type="button" className="secondary-button" disabled={template.messages.length < 2}
                  onClick={() => setTemplate(t => ({ ...t, messages: t.messages.filter(item => item.id !== m.id) }))}>
                  Remove message {index + 1}
                </button>
              </fieldset>
            ))}
            <div className={styles.toolbar}>
              <button type="button" className="secondary-button" disabled={template.messages.length >= MAX_PREVIEW_MESSAGES}
                onClick={addMessage}>Add message</button>
              <button type="submit" className={styles.done}>✓ Save &amp; preview</button>
            </div>
          </form>
        ) : null}
        <PreviewPanel template={template} headingRef={heading} onAddLine={addPreviewLine} />
      </div>
      <dialog ref={fullscreen} className={styles.fullscreen} aria-label="Full-screen chat preview">
        <div className={styles.fullscreenTools}>
          <button type="button" className="secondary-button" onClick={() => fullscreen.current?.close()}>Exit full screen</button>
        </div>
        <PreviewPanel template={template} onAddLine={addPreviewLine} />
      </dialog>
    </section>
  );
}

function PreviewPanel({ template, headingRef, onAddLine }: {
  template: PreviewTemplate;
  headingRef?: Ref<HTMLHeadingElement>;
  onAddLine: (body: string) => void;
}) {
  const [line, setLine] = useState("");
  const messages = useRef<HTMLDivElement>(null);
  const full = template.messages.length >= MAX_PREVIEW_MESSAGES;

  function submitLine(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body = line.trim();
    if (!body || full) return;
    onAddLine(body);
    setLine("");
    requestAnimationFrame(() => {
      const pane = messages.current;
      if (pane) pane.scrollTop = pane.scrollHeight;
    });
  }

  return (
    <section className={styles.preview} data-brand={template.brand} aria-label="Template conversation">
          <div className={styles.brandBar}>
            <strong>{template.brand === "velocity" ? "Velocity Logistics" : "UNLXCK"}</strong>
            <span>Preview</span>
          </div>
          <header className={chat.threadHeader}>
            {template.brand === "velocity" ? (
              <a href="https://www.google.com/maps" className={styles.mapsLink} referrerPolicy="no-referrer">
                <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                  <path d="M10.5 3 5.5 8l5 5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
                Back to Maps
              </a>
            ) : null}
            <div className={`${chat.avatar} ${chat.avatarSmall} ${styles.avatar}`} aria-hidden="true">
              {template.recipient.trim().split(/\s+/).slice(0, 2).map(word => word[0]).join("").toUpperCase() || "?"}
            </div>
            <div className={`${chat.threadTitle} ${styles.threadTitle}`}>
              <h2 tabIndex={-1} ref={headingRef}>{template.recipient || "Recipient"}</h2>
              <small>From {template.sender || "You"}</small>
            </div>
          </header>
          <div ref={messages} className={chat.messages} role="region" aria-label="Example messages" tabIndex={0}>
            {template.messages.map((m, index) => (
              <Fragment key={m.id}>
                {m.date && template.messages[index - 1]?.date !== m.date ? (
                  <p className={chat.day}><span>{safeDateLabel(m.date)}</span></p>
                ) : null}
                <div className={`${chat.message} ${m.side === "sender" ? chat.mine : chat.theirs}`}>
                  <div className={chat.bubble}>
                    <span className="sr-only">{m.side === "sender" ? template.sender : template.recipient}: </span>
                    <span className={chat.body}>{m.body || "…"}</span>
                    <span className={chat.meta}>{m.time}</span>
                  </div>
                </div>
              </Fragment>
            ))}
          </div>
          {template.brand === "velocity" ? (
            <form className={`${chat.composer} ${styles.composer}`} onSubmit={submitLine} aria-label="Add a preview message">
              <input aria-label="Message" placeholder={full ? "Message limit reached" : "Type a message…"}
                maxLength={2000} value={line} disabled={full} enterKeyHint="done"
                onChange={event => setLine(event.target.value)} />
              <button className={styles.done} type="submit" disabled={full || !line.trim()}>Add</button>
            </form>
          ) : null}
        </section>
  );
}

function safeDateLabel(value: string) {
  try { return previewDateLabel(value); } catch { return value; }
}

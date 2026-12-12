"use client";

import Link from "next/link";
import { Fragment, useEffect, useRef, useState, type FormEvent, type Ref } from "react";
import { useAppSession } from "@/components/auth-provider";
import {
  MAX_PREVIEW_MESSAGES, PREVIEW_SEED, previewDateLabel, previewStorageKey, readPreviewTemplate,
  type PreviewBrand, type PreviewJob, type PreviewMessage, type PreviewSide, type PreviewTemplate,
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

  function updateJob(patch: Partial<PreviewJob>) {
    setTemplate(current => ({ ...current, job: { ...current.job, ...patch } }));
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
      setError("Enter both names, valid job details, and text, date and time for each message.");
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
            {template.brand === "velocity" ? (
              <fieldset>
                <legend>Job details</legend>
                <label>Tracking number
                  <input required maxLength={48} value={template.job.trackingNumber}
                    onChange={e => updateJob({ trackingNumber: e.target.value })} />
                </label>
                <div className={styles.dateFields}>
                  <label>Current stop
                    <input required type="number" inputMode="numeric" min={1} max={template.job.totalStops || 999}
                      value={template.job.currentStop || ""} onChange={e => updateJob({ currentStop: Number(e.target.value) })} />
                  </label>
                  <label>Total stops
                    <input required type="number" inputMode="numeric" min={template.job.currentStop || 1} max={999}
                      value={template.job.totalStops || ""} onChange={e => updateJob({ totalStops: Number(e.target.value) })} />
                  </label>
                </div>
              </fieldset>
            ) : null}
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
        <PreviewPanel template={template} headingRef={heading} />
      </div>
      <dialog ref={fullscreen} className={styles.fullscreen} aria-label="Full-screen chat preview">
        <div className={styles.fullscreenTools}>
          <button type="button" className="secondary-button" onClick={() => fullscreen.current?.close()}>Exit full screen</button>
        </div>
        <PreviewPanel template={template} />
      </dialog>
    </section>
  );
}

function PreviewPanel({ template, headingRef }: { template: PreviewTemplate; headingRef?: Ref<HTMLHeadingElement> }) {
  return (
    <section className={styles.preview} data-brand={template.brand} aria-label="Template conversation">
          <div className={styles.brandBar}>
            <strong>{template.brand === "velocity" ? "Velocity Logistics" : "UNLXCK"}</strong>
            {template.brand === "unlxck" ? <span>Preview</span> : null}
          </div>
          <header className={`${chat.threadHeader} ${styles.contactBar}`}>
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
            {template.brand === "velocity" ? (
              <span className={styles.phone} role="img" aria-label="Phone icon, calling unavailable in preview">
                <svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72l.66 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.23a2 2 0 0 1 2.11-.45l2.81.66A2 2 0 0 1 22 16.92z" />
                </svg>
              </span>
            ) : null}
          </header>
          {template.brand === "velocity" ? (
            <div className={styles.jobBar} role="group" aria-label="Job details">
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="m12 3 8 4.5v9L12 21l-8-4.5v-9L12 3Zm-8 4.5L12 12m0 0 8-4.5M12 12v9" />
              </svg>
              <div>
                <strong>{template.job.trackingNumber.trim() ? `Job #${template.job.trackingNumber.trim().replace(/^#/, "")}` : "Job reference"}</strong>
                <small>Stop {template.job.currentStop || "–"} of {template.job.totalStops || "–"}</small>
              </div>
              <span className={styles.jobStatus}>Preview</span>
            </div>
          ) : null}
          <div className={`${chat.messages} ${styles.messagePane}`} role="region" aria-label="Example messages" tabIndex={0}>
            {template.messages.map((m, index) => (
              <Fragment key={m.id}>
                {m.date && template.messages[index - 1]?.date !== m.date ? (
                  <p className={`${chat.day} ${styles.dateDivider}`}><span>{safeDateLabel(m.date)}</span></p>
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
        </section>
  );
}

function safeDateLabel(value: string) {
  try { return previewDateLabel(value); } catch { return value; }
}

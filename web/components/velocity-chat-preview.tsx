"use client";

import Link from "next/link";
import { Fragment, useEffect, useRef, useState, type FormEvent } from "react";
import { useAppSession } from "@/components/auth-provider";
import {
  MAX_DEMO_THREADS, MAX_PREVIEW_MESSAGES, demoLocalDateTime, demoMessageOrder,
  demoStorageKey, demoWorkspaceFromLegacy, previewDateLabel, previewStorageKey,
  readDemoWorkspace, readPreviewTemplate, type DemoWorkspace, type PreviewBrand,
  type PreviewMessage, type PreviewSide, type PreviewTemplate,
} from "@/lib/chat-preview";
import styles from "./velocity-chat-preview.module.css";

export function VelocityChatPreview() {
  const { session, me, isMeHydrated } = useAppSession();
  const userId = session?.user_id;
  if (!userId || !isMeHydrated || me?.profile.role !== "admin") return null;
  return <ChatView key={userId} userId={userId} />;
}

function ChatView({ userId }: { userId: string }) {
  const key = demoStorageKey(userId);
  const [workspace, setWorkspace] = useState<DemoWorkspace>(() => {
    try {
      return readDemoWorkspace(window.localStorage.getItem(key)) ??
        demoWorkspaceFromLegacy(window.localStorage.getItem(previewStorageKey(userId)));
    } catch { return demoWorkspaceFromLegacy(null); }
  });
  const selected = workspace.threads.find(item => item.id === workspace.selectedId)!;
  const [setup, setSetup] = useState<"new" | "rename" | null>(null);
  const [error, setError] = useState("");
  const conversationLabel = selected.template.brand === "velocity" ? "VELOCITY LOGISTICS" : "UNLXCK";

  function commit(next: DemoWorkspace) {
    setWorkspace(next);
    try {
      window.localStorage.setItem(key, JSON.stringify(next));
      setError("");
    } catch { setError("This browser couldn’t save. These changes are only visible until you leave."); }
  }

  function saveTemplate(template: PreviewTemplate) {
    commit({ ...workspace, threads: workspace.threads.map(thread =>
      thread.id === selected.id ? { ...thread, template } : thread) });
  }

  function saveNames(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const sender = String(data.get("sender") ?? "").trim();
    const recipient = String(data.get("recipient") ?? "").trim();
    if (!sender || !recipient) return;
    if (setup === "new") {
      if (workspace.threads.length >= MAX_DEMO_THREADS) return;
      const id = crypto.randomUUID();
      commit({ selectedId: id, threads: [...workspace.threads, {
        id, template: { brand: selected.template.brand, sender, recipient, messages: [] },
      }] });
    } else {
      saveTemplate({ ...selected.template, sender, recipient });
    }
    setSetup(null);
  }

  return (
    <section className={styles.workspace} data-brand={selected.template.brand} aria-label="Admin Chat View">
      <header className={styles.top}>
        <div>
          <p>ADMIN TERMINAL / {conversationLabel}</p>
          <h1>Chat View</h1>
        </div>
        <Link href="/admin">Back to admin</Link>
      </header>
      <div className={styles.notice}>DEMO MODE · Local templates only. Nothing is sent.</div>
      {error ? <p className={styles.error} role="alert">{error}</p> : null}
      <div className={styles.desk}>
        <aside className={styles.sidebar} aria-label="Conversation controls">
          <label>Brand
            <select value={selected.template.brand} onChange={event => {
              const brand = event.target.value as PreviewBrand;
              saveTemplate({ ...selected.template, brand });
            }}>
              <option value="velocity">Velocity Logistics</option>
              <option value="unlxck">UNLXCK</option>
            </select>
          </label>
          <label>Recipient
            <select value={selected.id} onChange={event => {
              setSetup(null);
              commit({ ...workspace, selectedId: event.target.value });
            }}>
              {workspace.threads.map(thread => <option key={thread.id} value={thread.id}>{thread.template.recipient}</option>)}
            </select>
          </label>
          <div className={styles.actions}>
            <button type="button" disabled={workspace.threads.length >= MAX_DEMO_THREADS}
              onClick={() => setSetup(setup === "new" ? null : "new")}>+ New recipient</button>
            <button type="button" onClick={() => setSetup(setup === "rename" ? null : "rename")}>Edit names</button>
          </div>
          {setup ? (
            <form key={setup + selected.id} className={styles.names} onSubmit={saveNames} aria-label="Conversation names">
              <label>Your display name<input name="sender" defaultValue={selected.template.sender} required maxLength={80} /></label>
              <label>Recipient display name<input name="recipient" defaultValue={setup === "rename" ? selected.template.recipient : ""}
                required maxLength={80} /></label>
              <div className={styles.actions}>
                <button type="submit">{setup === "new" ? "Open demo chat" : "✓ Save names"}</button>
                <button type="button" onClick={() => setSetup(null)}>Cancel</button>
              </div>
            </form>
          ) : null}
        </aside>
        <Conversation key={selected.id} template={selected.template} onSave={saveTemplate} />
      </div>
    </section>
  );
}

function Conversation({ template, onSave }: {
  template: PreviewTemplate; onSave: (value: PreviewTemplate) => void;
}) {
  const [body, setBody] = useState("");
  const [side, setSide] = useState<PreviewSide>("sender");
  const [editing, setEditing] = useState<PreviewMessage | null>(null);
  const [error, setError] = useState("");
  const composer = useRef<HTMLTextAreaElement>(null);
  const transcript = useRef<HTMLDivElement>(null);
  const scrollNext = useRef(true);
  const messages = [...template.messages].sort(demoMessageOrder);

  useEffect(() => {
    if (scrollNext.current && transcript.current) {
      transcript.current.scrollTop = transcript.current.scrollHeight;
      scrollNext.current = false;
    }
  }, [template.messages.length]);

  function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!body.trim() || template.messages.length >= MAX_PREVIEW_MESSAGES) return;
    scrollNext.current = true;
    onSave({ ...template, messages: [...template.messages, {
      id: crypto.randomUUID(), side, body: body.trim(), ...demoLocalDateTime(new Date()),
    }] });
    setBody("");
    composer.current?.focus();
  }

  function saveEdit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editing) return;
    const next = readPreviewTemplate(JSON.stringify({
      ...template, messages: template.messages.map(m => m.id === editing.id ? editing : m),
    }));
    if (!next) { setError("Enter message text and a valid date and time."); return; }
    onSave(next);
    setEditing(null);
  }

  return (
    <section className={styles.conversation} aria-label="Demo conversation">
      <header className={styles.conversationHead}>
        <div><h2>{template.recipient}</h2><p>Operator: {template.sender}</p></div>
        <span>LOCAL DEMO</span>
      </header>
      <div ref={transcript} className={styles.transcript} role="region" aria-label="Demo messages" tabIndex={0}>
        {!messages.length ? <p className={styles.empty}>No entries. Add a demo message below.</p> : null}
        {messages.map((m, index) => (
          <Fragment key={m.id}>
            {messages[index - 1]?.date !== m.date ? <p className={styles.day}>{previewDateLabel(m.date)}</p> : null}
            <article className={styles.entry} data-side={m.side}>
              {editing?.id === m.id ? (
                <form className={styles.inline} onSubmit={saveEdit} aria-label="Edit message">
                  {error ? <p className={styles.error} role="alert">{error}</p> : null}
                  <label>Message text<textarea required rows={2} maxLength={2000} value={editing.body}
                    onChange={e => setEditing({ ...editing, body: e.target.value })} /></label>
                  <div className={styles.fields}>
                    <label>Date<input type="date" required value={editing.date}
                      onChange={e => setEditing({ ...editing, date: e.target.value })} /></label>
                    <label>Time<input type="time" required value={editing.time}
                      onChange={e => setEditing({ ...editing, time: e.target.value })} /></label>
                    <label>From<select value={editing.side} onChange={e => {
                      setEditing({ ...editing, side: e.target.value as PreviewSide });
                    }}>
                      <option value="sender">{template.sender}</option><option value="recipient">{template.recipient}</option>
                    </select></label>
                  </div>
                  <div className={styles.actions}>
                    <button type="submit">✓ Save message</button>
                    <button type="button" onClick={() => setEditing(null)}>Cancel</button>
                    <button type="button" onClick={() => {
                      onSave({ ...template, messages: template.messages.filter(item => item.id !== m.id) }); setEditing(null);
                    }}>Remove entry</button>
                  </div>
                </form>
              ) : (
                <button type="button" className={styles.bubble} aria-label={`Edit message ${index + 1}`}
                  aria-describedby={"demo-body-" + m.id} onClick={() => { setError(""); setEditing(m); }}>
                  <span className={styles.byline}>{m.side === "sender" ? template.sender : template.recipient}</span>
                  <span id={"demo-body-" + m.id} className={styles.messageText}>{m.body}</span>
                  <span className={styles.entryMeta}>DEMO · {m.time} · Edit</span>
                </button>
              )}
            </article>
          </Fragment>
        ))}
      </div>
      <form className={styles.composer} aria-label="Add demo message" onSubmit={add}>
        <label>From<select value={side} onChange={e => setSide(e.target.value as PreviewSide)}>
          <option value="sender">{template.sender}</option><option value="recipient">{template.recipient}</option>
        </select></label>
        <label>Demo message<textarea ref={composer} rows={2} maxLength={2000} value={body}
          placeholder="Type a demo message…" onChange={e => setBody(e.target.value)}
          onKeyDown={e => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              e.currentTarget.form?.requestSubmit();
            }
          }} /></label>
        <button type="submit" disabled={!body.trim() || template.messages.length >= MAX_PREVIEW_MESSAGES}>Add to demo</button>
      </form>
    </section>
  );
}

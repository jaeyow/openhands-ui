"use client";

import { useEffect, useRef, useState } from "react";
import { api, Chat } from "@/lib/api";
import { useFactory } from "./FactoryShell";

const EMPTY: Chat = { messages: [], pending: false };

export default function ChatDock() {
  const { selected, select, refresh } = useFactory();
  const [state, setState] = useState<{ id: number | null; chat: Chat }>({ id: null, chat: EMPTY });
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [open, setOpen] = useState(true);
  const [sending, setSending] = useState(false);
  const listRef = useRef<HTMLDivElement>(null);
  const featureId = selected?.id ?? null;
  const chat = state.id === featureId ? state.chat : EMPTY;

  useEffect(() => {
    if (featureId === null) return;
    let stop = false;
    const poll = async () => {
      try {
        const c = await api.chat(featureId);
        if (!stop) setState({ id: featureId, chat: c });
      } catch {
        /* retry on the next tick */
      }
    };
    void poll();
    const t = setInterval(poll, 2000);
    return () => {
      stop = true;
      clearInterval(t);
    };
  }, [featureId]);

  useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight });
  }, [chat.messages.length, chat.pending, open]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const value = text.trim();
    if (!value || sending) return;
    setSending(true);
    setError("");
    try {
      if (featureId === null) {
        const f = await api.createFeature(value);
        select(f.id);
        await refresh();
      } else {
        await api.send(featureId, value);
        setState({ id: featureId, chat: await api.chat(featureId) });
      }
      setText("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send");
    } finally {
      setSending(false);
    }
  }

  const busy = chat.pending || sending;

  return (
    <section className={`dock ${open ? "open" : ""}`} aria-label="Orchestrator chat">
      <button type="button" className="dock-handle" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span>Orchestrator</span>
        <span>{busy ? "replying…" : open ? "Hide ▾" : "Show ▴"}</span>
      </button>
      {open && (
        <div className="messages" ref={listRef} aria-live="polite">
          {chat.messages.length === 0 && (
            <p className="hint">
              {featureId === null
                ? "Describe a feature idea and the Orchestrator will start asking questions."
                : "No messages yet."}
            </p>
          )}
          {chat.messages.map((m) => (
            <div key={m.id} className={`bubble ${m.kind === "chat.error" ? "error" : m.from}`}>
              <div className="who">{m.kind === "chat.error" ? "Factory" : m.from === "owner" ? "You" : "Orchestrator"}</div>
              <div className="text">{m.text}</div>
            </div>
          ))}
          {chat.pending && <div className="bubble orchestrator pending">Thinking…</div>}
        </div>
      )}
      {error && <p className="error-line" role="alert">{error}</p>}
      <form onSubmit={submit} className="composer">
        <textarea
          aria-label="Message to the Orchestrator"
          value={text}
          rows={2}
          placeholder={featureId === null ? "Describe a feature idea…" : "Message the Orchestrator…"}
          onChange={(e) => setText(e.target.value)}
        />
        <button type="submit" disabled={!text.trim() || busy}>Send</button>
      </form>
    </section>
  );
}

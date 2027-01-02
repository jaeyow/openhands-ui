"use client";

import { useState } from "react";
import { api, Ticket } from "@/lib/api";

/** Edit, delete and move buttons for a ticket that has not started. `todo` is every To do ticket in board order. */
export default function TodoTicketActions({ featureId, ticket, todo, onChange }: {
  featureId: number; ticket: Ticket; todo: Ticket[]; onChange: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(ticket.title);
  const [what, setWhat] = useState(ticket.body);
  const [criteria, setCriteria] = useState(ticket.acceptance.join("\n"));
  const [blockedBy, setBlockedBy] = useState(ticket.blocked_by.join(", "));
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const index = todo.findIndex((t) => t.seq === ticket.seq);

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await action();
      onChange();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  }

  function move(by: -1 | 1) {
    const order = todo.map((t) => t.seq);
    [order[index], order[index + by]] = [order[index + by], order[index]];
    return run(() => api.reorderTickets(featureId, order));
  }

  if (editing) {
    return (
      <form className="add-ticket" onSubmit={(e) => {
        e.preventDefault();
        run(async () => {
          await api.editTicket(featureId, ticket.seq, {
            title, what_to_build: what, acceptance: criteria.split("\n").map((c) => c.trim()).filter(Boolean),
            blocked_by: blockedBy.split(/[\s,]+/).filter(Boolean).map(Number),
          });
          setEditing(false);
        });
      }}>
        <label>Title <input value={title} onChange={(e) => setTitle(e.target.value)} required maxLength={200} /></label>
        <label>What to build <textarea value={what} onChange={(e) => setWhat(e.target.value)} required rows={4} /></label>
        <label>Acceptance criteria (one per line)
          <textarea value={criteria} onChange={(e) => setCriteria(e.target.value)} rows={3} />
        </label>
        <label>Waits for tickets (numbers)
          <input value={blockedBy} onChange={(e) => setBlockedBy(e.target.value)} inputMode="numeric" />
        </label>
        <div className="controls">
          <button type="submit" disabled={busy || !title.trim() || !what.trim()}>Save</button>
          <button type="button" className="secondary" onClick={() => setEditing(false)}>Cancel</button>
        </div>
        {error && <p className="error-line" role="alert">{error}</p>}
      </form>
    );
  }
  return (
    <div className="controls ticket-actions">
      <button className="secondary" disabled={busy || index <= 0} aria-label={`Move ticket ${ticket.seq} up`} onClick={() => move(-1)}>↑</button>
      <button className="secondary" disabled={busy || index < 0 || index >= todo.length - 1} aria-label={`Move ticket ${ticket.seq} down`} onClick={() => move(1)}>↓</button>
      <button className="secondary" disabled={busy} onClick={() => setEditing(true)}>Edit</button>
      {!confirmDelete ? (
        <button className="secondary" disabled={busy} onClick={() => setConfirmDelete(true)}>Delete</button>
      ) : (
        <>
          <button className="danger" disabled={busy} onClick={() => run(() => api.deleteTicket(featureId, ticket.seq))}>Yes, delete</button>
          <button className="secondary" onClick={() => setConfirmDelete(false)}>No</button>
        </>
      )}
      {error && <p className="error-line" role="alert">{error}</p>}
    </div>
  );
}

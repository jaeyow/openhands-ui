"use client";

import { useState } from "react";
import { api, Feature } from "@/lib/api";
import { useFactory } from "./FactoryShell";

export default function AddTicket({ feature }: { feature: Feature }) {
  const { refresh } = useFactory();
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [what, setWhat] = useState("");
  const [criteria, setCriteria] = useState("");
  const [kind, setKind] = useState("code");
  const [blockedBy, setBlockedBy] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  if (!["building", "imported"].includes(feature.step) || ["abandoned", "completed"].includes(feature.status)) return null;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api.addTicket(feature.id, {
        title, what_to_build: what, kind,
        blocked_by: blockedBy.split(/[\s,]+/).filter(Boolean).map(Number),
        acceptance: criteria.split("\n").map((c) => c.trim()).filter(Boolean),
      });
      setTitle(""); setWhat(""); setCriteria(""); setKind("code"); setBlockedBy(""); setOpen(false);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <div className="controls">
        <button className="secondary" onClick={() => setOpen(true)}>Add a ticket</button>
      </div>
    );
  }
  return (
    <form className="add-ticket" onSubmit={submit} aria-label="Add a ticket">
      <p>It becomes the next ticket and is built after the ones already planned.</p>
      <label>Title <input value={title} onChange={(e) => setTitle(e.target.value)} required maxLength={200} /></label>
      <label>What to build <textarea value={what} onChange={(e) => setWhat(e.target.value)} required rows={4} /></label>
      <label>Acceptance criteria (one per line)
        <textarea value={criteria} onChange={(e) => setCriteria(e.target.value)} rows={3} />
      </label>
      <label>Waits for tickets (numbers, optional)
        <input value={blockedBy} onChange={(e) => setBlockedBy(e.target.value)} placeholder="e.g. 2, 3" inputMode="numeric" />
      </label>
      <label>Kind
        <select value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="code">Code</option>
          <option value="writing">Writing</option>
        </select>
      </label>
      <div className="controls">
        <button type="submit" disabled={busy || !title.trim() || !what.trim()}>Add ticket</button>
        <button type="button" className="secondary" onClick={() => setOpen(false)}>Cancel</button>
      </div>
      {error && <p className="error-line" role="alert">{error}</p>}
    </form>
  );
}

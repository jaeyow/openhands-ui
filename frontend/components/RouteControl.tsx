"use client";

import { useState } from "react";
import { api, Ticket } from "@/lib/api";

const NAMES: Record<string, string> = { omp: "omp with Qwen4", "claude-code": "Claude Code", default: "OpenHands default agent (Qwen4)" };

export default function RouteControl({ featureId, ticket }: { featureId: number; ticket: Ticket }) {
  const [choice, setChoice] = useState(ticket.route_override ?? "");
  const [reason, setReason] = useState(ticket.route_override_reason ?? "");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const done = ticket.stage === "completed";

  async function save() {
    setError("");
    try {
      const r = await api.setRoute(featureId, ticket.seq, choice || null, reason.trim());
      setNote(choice ? `Saved. It applies ${r.applies}.` : "Override cleared. The routing rules decide.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save");
    }
  }

  return (
    <div className="route">
      <h3>Agent</h3>
      <p>
        {ticket.route_profile ? <><strong>{NAMES[ticket.route_profile] ?? ticket.route_profile}</strong>. {ticket.route_reason}</>
          : "Not started yet. The routing rules will choose when the ticket starts."}
      </p>
      {!done && (
        <div className="route-form">
          <label htmlFor="route-choice">Override the agent</label>
          <select id="route-choice" value={choice} onChange={(e) => setChoice(e.target.value)}>
            <option value="">Automatic (routing rules)</option>
            <option value="omp">omp with Qwen4</option>
            <option value="claude-code">Claude Code</option>
            <option value="default">OpenHands default agent (Qwen4)</option>
          </select>
          <label htmlFor="route-reason">Reason (kept on record)</label>
          <input id="route-reason" value={reason} onChange={(e) => setReason(e.target.value)} />
          <button type="button" onClick={save}>Save</button>
          {note && <p className="meta">{note}</p>}
          {error && <p className="error-line" role="alert">{error}</p>}
        </div>
      )}
    </div>
  );
}

"use client";

import { useState } from "react";
import { api, Feature, Ticket } from "@/lib/api";
import { useFactory } from "./FactoryShell";

export default function ControlBar({ feature, tickets }: { feature: Feature; tickets: Ticket[] }) {
  const { refresh } = useFactory();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirmAbandon, setConfirmAbandon] = useState(false);
  const running = tickets.find((t) => ["in_progress", "reviewing", "verifying"].includes(t.stage));

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await action();
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  }

  const building = feature.step === "building" || feature.step === "built";
  if (!building || ["abandoned", "completed"].includes(feature.status)) return null;

  return (
    <div className="controls" role="group" aria-label="Controls">
      {feature.status === "active" && (
        <button disabled={busy} onClick={() => run(() => api.pause(feature.id))}>Pause</button>
      )}
      {feature.status === "paused" && (
        <>
          <span className="pill">{feature.pause_state === "pausing" ? "Pausing… the agent is finishing its step" : "Paused"}</span>
          <button disabled={busy} onClick={() => run(() => api.resume(feature.id))}>Resume</button>
        </>
      )}
      {running && feature.status !== "waiting_on_me" && (
        <button className="danger" disabled={busy} onClick={() => run(() => api.cancelTicket(feature.id, running.seq))}>
          {running.system ? "Cancel the whole-feature check" : `Cancel ticket ${running.seq}`}
        </button>
      )}
      {!confirmAbandon ? (
        <button className="secondary" disabled={busy} onClick={() => setConfirmAbandon(true)}>Abandon…</button>
      ) : (
        <>
          <span className="pill warn">Abandon this feature? History and branch are kept.</span>
          <button className="danger" disabled={busy} onClick={() => run(() => api.abandon(feature.id, "abandoned from the board"))}>
            Yes, abandon
          </button>
          <button className="secondary" onClick={() => setConfirmAbandon(false)}>No</button>
        </>
      )}
      {error && <p className="error-line" role="alert">{error}</p>}
    </div>
  );
}

"use client";

import { useState } from "react";
import { api, Feature } from "@/lib/api";
import { useFactory } from "./FactoryShell";

export default function AttentionPanel({ feature }: { feature: Feature }) {
  const { refresh } = useFactory();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const att = feature.attention;
  if (!att || feature.status !== "waiting_on_me") return null;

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

  const seq = att.ticket;
  return (
    <section className="attention" role="alert" aria-label="Needs you">
      <h3>Needs you</h3>
      <p>{att.message}</p>
      <div className="row">
        {att.options.includes("raise") && (
          <button disabled={busy} onClick={() => run(() => api.raiseCap(feature.id))}>Raise the cap and continue</button>
        )}
        {att.options.includes("replan") && (
          <button disabled={busy} onClick={() => run(() => api.replan(feature.id))}>Plan fix tickets</button>
        )}
        {att.options.includes("retry_publish") && (
          <button disabled={busy} onClick={() => run(() => api.retryPublish(feature.id))}>Try publishing again</button>
        )}
        {att.options.includes("retry") && seq !== null && (
          <button className="secondary" disabled={busy} onClick={() => run(() => api.retryTicket(feature.id, seq))}>
            {seq < 0 ? "Run the whole-feature check again" : `Retry ticket ${seq} from scratch`}
          </button>
        )}
        {att.options.includes("abandon") && (
          <button className="danger" disabled={busy} onClick={() => run(() => api.abandon(feature.id, `abandoned after: ${att.kind}`))}>
            Abandon feature
          </button>
        )}
      </div>
      {seq !== null && seq > 0 && <p className="meta">You can also change the agent for ticket {seq} on its ticket page, then retry.</p>}
      {error && <p className="error-line" role="alert">{error}</p>}
    </section>
  );
}

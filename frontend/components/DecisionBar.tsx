"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { useFactory } from "./FactoryShell";

export default function DecisionBar({
  approveLabel, onApprove, onSendBack,
}: {
  approveLabel: string;
  onApprove: () => Promise<unknown>;
  onSendBack: (reason: string) => Promise<unknown>;
}) {
  const router = useRouter();
  const { refresh } = useFactory();
  const [sendingBack, setSendingBack] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function decide(action: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await action();
      await refresh();
      router.push("/");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="decision">
      {sendingBack ? (
        <>
          <label htmlFor="reason">What should change?</label>
          <textarea id="reason" rows={4} value={reason} onChange={(e) => setReason(e.target.value)} />
          <div className="row">
            <button className="secondary" onClick={() => setSendingBack(false)} disabled={busy}>Cancel</button>
            <button disabled={!reason.trim() || busy} onClick={() => decide(() => onSendBack(reason.trim()))}>
              Send back
            </button>
          </div>
        </>
      ) : (
        <div className="row">
          <button className="secondary" onClick={() => setSendingBack(true)} disabled={busy}>Send back…</button>
          <button disabled={busy} onClick={() => decide(onApprove)}>{approveLabel}</button>
        </div>
      )}
      {error && <p className="error-line" role="alert">{error}</p>}
    </div>
  );
}

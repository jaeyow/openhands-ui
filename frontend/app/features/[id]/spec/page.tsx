"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import ReactMarkdown from "react-markdown";
import { api, Spec } from "@/lib/api";
import { useFactory } from "@/components/FactoryShell";

export default function SpecScreen() {
  const id = Number(useParams<{ id: string }>().id);
  const router = useRouter();
  const { features, refresh } = useFactory();
  const feature = features.find((f) => f.id === id);
  const [spec, setSpec] = useState<Spec | null>(null);
  const [missing, setMissing] = useState(false);
  const [reason, setReason] = useState("");
  const [sendingBack, setSendingBack] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let stop = false;
    const load = () =>
      api.spec(id).then((s) => { if (!stop) { setSpec(s); setMissing(false); } }).catch(() => { if (!stop) setMissing(true); });
    load();
    const t = setInterval(load, 3000);
    return () => { stop = true; clearInterval(t); };
  }, [id]);

  const waiting = feature?.step === "spec_review" && spec?.status === "pending";

  async function decide(action: () => Promise<unknown>, after: () => void) {
    setBusy(true);
    setError("");
    try {
      await action();
      await refresh();
      after();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="screen">
      <p><Link href="/">← Board</Link></p>
      <h2>Spec{spec ? ` · version ${spec.version}` : ""}</h2>
      {missing && !spec && <p className="hint">No Spec yet. The Orchestrator is still interviewing you; answer in the chat below.</p>}
      {spec && (
        <>
          <p className="meta">
            {feature?.title ?? spec.title} ·{" "}
            <span className={`chip ${spec.status === "pending" ? "waiting_on_me" : "active"}`}>
              {spec.status === "pending" ? "Waiting for you" : spec.status === "approved" ? "Approved" : "Sent back"}
            </span>
          </p>
          <article className="doc"><ReactMarkdown>{spec.markdown}</ReactMarkdown></article>
          {waiting && (
            <div className="decision">
              {sendingBack ? (
                <>
                  <label htmlFor="reason">What should change?</label>
                  <textarea id="reason" rows={4} value={reason} onChange={(e) => setReason(e.target.value)} />
                  <div className="row">
                    <button className="secondary" onClick={() => setSendingBack(false)} disabled={busy}>Cancel</button>
                    <button
                      disabled={!reason.trim() || busy}
                      onClick={() => decide(() => api.sendBackSpec(id, reason.trim()), () => router.push("/"))}
                    >
                      Send back
                    </button>
                  </div>
                </>
              ) : (
                <div className="row">
                  <button className="secondary" onClick={() => setSendingBack(true)} disabled={busy}>Send back…</button>
                  <button disabled={busy} onClick={() => decide(() => api.approveSpec(id), () => router.push("/"))}>
                    Approve Spec
                  </button>
                </div>
              )}
              {error && <p className="error-line" role="alert">{error}</p>}
            </div>
          )}
        </>
      )}
    </main>
  );
}

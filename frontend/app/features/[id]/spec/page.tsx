"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import ReactMarkdown from "react-markdown";
import { api, Spec } from "@/lib/api";
import DecisionBar from "@/components/DecisionBar";
import { useFactory } from "@/components/FactoryShell";

export default function SpecScreen() {
  const id = Number(useParams<{ id: string }>().id);
  const { features } = useFactory();
  const feature = features.find((f) => f.id === id);
  const [spec, setSpec] = useState<Spec | null>(null);
  const [missing, setMissing] = useState(false);

  useEffect(() => {
    let stop = false;
    const load = () =>
      api.spec(id).then((s) => { if (!stop) { setSpec(s); setMissing(false); } }).catch(() => { if (!stop) setMissing(true); });
    load();
    const t = setInterval(load, 3000);
    return () => { stop = true; clearInterval(t); };
  }, [id]);

  const waiting = feature?.step === "spec_review" && spec?.status === "pending";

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
            <DecisionBar
              approveLabel="Approve Spec"
              onApprove={() => api.approveSpec(id)}
              onSendBack={(reason) => api.sendBackSpec(id, reason)}
            />
          )}
        </>
      )}
    </main>
  );
}

"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { api, TicketSet } from "@/lib/api";
import DecisionBar from "@/components/DecisionBar";
import { useFactory } from "@/components/FactoryShell";

export default function TicketSetScreen() {
  const id = Number(useParams<{ id: string }>().id);
  const { features } = useFactory();
  const feature = features.find((f) => f.id === id);
  const [set, setSet] = useState<TicketSet | null>(null);
  const [missing, setMissing] = useState(false);

  useEffect(() => {
    let stop = false;
    const load = () =>
      api.ticketSet(id).then((s) => { if (!stop) { setSet(s); setMissing(false); } }).catch(() => { if (!stop) setMissing(true); });
    load();
    const t = setInterval(load, 3000);
    return () => { stop = true; clearInterval(t); };
  }, [id]);

  const waiting = feature?.step === "tickets_review" && set?.status === "pending";

  return (
    <main className="screen">
      <p><Link href="/">← Board</Link></p>
      <h2>Tickets{set ? ` · version ${set.version}` : ""}</h2>
      {missing && !set && <p className="hint">No Ticket set yet. The Orchestrator is still planning it.</p>}
      {set && (
        <>
          <p className="meta">
            {feature?.title} · {set.tickets.length} tickets, built one at a time in this order ·{" "}
            <span className={`chip ${set.status === "pending" ? "waiting_on_me" : "active"}`}>
              {set.status === "pending" ? "Waiting for you" : set.status === "approved" ? "Approved" : "Sent back"}
            </span>
          </p>
          <ol className="tickets">
            {set.tickets.map((t) => (
              <li key={t.seq} className="ticket-card">
                <h3>{t.seq}. {t.title}</h3>
                <p className="tags">
                  <span className="tag">{t.kind}</span>
                  {t.risk !== "none" && <span className="tag risk">risk: {t.risk}</span>}
                  <span className="tag">{t.blocked_by.length ? `blocked by ${t.blocked_by.join(", ")}` : "can start first"}</span>
                </p>
                <p>{t.what_to_build}</p>
                <ul>{t.acceptance.map((a) => <li key={a}>{a}</li>)}</ul>
              </li>
            ))}
          </ol>
          {waiting && (
            <DecisionBar
              approveLabel="Approve tickets"
              onApprove={() => api.approveTicketSet(id)}
              onSendBack={(reason) => api.sendBackTicketSet(id, reason)}
            />
          )}
        </>
      )}
    </main>
  );
}

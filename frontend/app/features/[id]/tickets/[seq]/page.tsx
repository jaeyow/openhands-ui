"use client";

import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { api, Proof, Ticket } from "@/lib/api";
import RouteControl from "@/components/RouteControl";
import { ActivityTab, ChangesTab, LogsTab, StatsTab } from "@/components/TicketTabs";
import TextProof from "@/components/TextProof";

const STAGE: Record<string, string> = {
  todo: "To do", in_progress: "In progress", reviewing: "Reviewing", verifying: "Verifying", completed: "Completed",
};

export default function TicketPage() {
  const { id, seq } = useParams<{ id: string; seq: string }>();
  const TABS = ["ticket", "activity", "changes", "proof", "stats", "logs"] as const;
  const asked = useSearchParams().get("tab") ?? "ticket";
  const tab = (TABS as readonly string[]).includes(asked) ? asked : "ticket";
  const [ticket, setTicket] = useState<Ticket | null>(null);
  const [proof, setProof] = useState<Proof | null>(null);
  const base = `/features/${id}/tickets/${seq}`;

  useEffect(() => {
    let stop = false;
    const load = () => {
      api.tickets(Number(id), true).then((ts) => { if (!stop) setTicket(ts.find((t) => t.seq === Number(seq)) ?? null); }).catch(() => {});
      api.proof(Number(id), Number(seq)).then((p) => { if (!stop) setProof(p); }).catch(() => {});
    };
    load();
    const t = setInterval(load, 3000);
    return () => { stop = true; clearInterval(t); };
  }, [id, seq]);

  const screenshots = proof?.items.filter((i) => i.kind === "screenshot") ?? [];
  const texts = proof?.items.filter((i) => i.kind !== "screenshot") ?? [];

  return (
    <main className="screen">
      <p><Link href="/">← Board</Link></p>
      <h2>#{seq} {ticket?.title ?? ""}</h2>
      {ticket && <p className="meta"><span className="chip active">{STAGE[ticket.stage] ?? ticket.stage}</span></p>}
      <nav className="tabs" aria-label="Ticket sections">
        {TABS.map((t) => (
          <Link key={t} href={t === "ticket" ? base : `${base}?tab=${t}`} className={tab === t ? "active" : ""}>
            {t[0].toUpperCase() + t.slice(1)}
          </Link>
        ))}
      </nav>

      {tab === "ticket" && ticket && (
        <section className="doc">
          <p>{ticket.body}</p>
          <h3>Acceptance criteria</h3>
          <ul>{ticket.acceptance.map((a) => <li key={a}>{a}</li>)}</ul>
          <p className="tags">
            <span className="tag">{ticket.kind}</span>
            {ticket.risk !== "none" && <span className="tag risk">risk: {ticket.risk}</span>}
            {ticket.blocked_by.length > 0 && <span className="tag">after {ticket.blocked_by.join(", ")}</span>}
          </p>
          <p className="meta">Size: {ticket.size} · Clarity: {ticket.clarity}</p>
          <RouteControl key={`${ticket.route_override}-${ticket.route_profile}`} featureId={Number(id)} ticket={ticket} />
        </section>
      )}

      {tab === "activity" && <ActivityTab id={Number(id)} seq={Number(seq)} />}
      {tab === "changes" && <ChangesTab id={Number(id)} seq={Number(seq)} />}
      {tab === "stats" && <StatsTab id={Number(id)} seq={Number(seq)} />}
      {tab === "logs" && <LogsTab id={Number(id)} seq={Number(seq)} />}

      {tab === "proof" && (
        <section>
          {proof?.preview && proof.preview.status !== "stopped" && (
            <p className="banner">
              Preview is running: <a href={proof.preview.url} target="_blank" rel="noreferrer">{proof.preview.url}</a>
            </p>
          )}
          {proof?.verdict && (
            <p className={`verdict ${proof.verdict.verdict}`}>
              Verifier: <strong>{proof.verdict.verdict.toUpperCase()}</strong> · {proof.verdict.notes}
            </p>
          )}
          {proof && proof.items.length === 0 && <p className="hint">No proof yet. It appears as the ticket passes its checks.</p>}
          <div className="shots">
            {screenshots.map((s) => (
              <figure key={s.id}>
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <a href={s.url} target="_blank" rel="noreferrer"><img src={s.url} alt={s.name} /></a>
                <figcaption>{s.name}</figcaption>
              </figure>
            ))}
          </div>
          {texts.map((t) => <TextProof key={t.id} item={t} />)}
        </section>
      )}
    </main>
  );
}

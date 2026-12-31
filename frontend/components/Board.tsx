"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, Ticket } from "@/lib/api";
import AddTicket from "./AddTicket";
import AttentionPanel from "./AttentionPanel";
import BackupBanner from "./BackupBanner";
import TodoTicketActions from "./TodoTicketActions";
import ControlBar from "./ControlBar";
import { useFactory } from "./FactoryShell";

const COLUMNS = [
  ["todo", "To do"],
  ["in_progress", "In progress"],
  ["reviewing", "Reviewing"],
  ["verifying", "Verifying"],
  ["completed", "Completed"],
] as const;

const STATUS_LABEL: Record<string, string> = {
  active: "Active",
  waiting_on_me: "Waiting on you",
  paused: "Paused",
  abandoned: "Abandoned",
  completed: "Completed",
};

export default function Board() {
  const { selected, refresh } = useFactory();
  const featureId = selected?.id ?? null;
  const [loaded, setLoaded] = useState<{ id: number | null; tickets: Ticket[] }>({ id: null, tickets: [] });
  const tickets = loaded.id === featureId ? loaded.tickets : [];

  const [reload, setReload] = useState(0);
  const todo = tickets.filter((t) => t.stage === "todo" && !t.system);
  const changeable = selected && ["building", "imported"].includes(selected.step) && selected.status !== "abandoned";

  useEffect(() => {
    if (featureId === null) return;
    let stop = false;
    const load = () =>
      api.tickets(featureId, true).then((t) => { if (!stop) setLoaded({ id: featureId, tickets: t }); }).catch(() => { /* retry */ });
    load();
    const t = setInterval(load, 3000);
    return () => { stop = true; clearInterval(t); };
  }, [featureId, reload]);
  return (
    <main>
      <BackupBanner />
      <div className="feature-head">
        {selected ? (
          <>
            <h2>{selected.title}</h2>
            <span className={`chip ${selected.status}`}>{STATUS_LABEL[selected.status] ?? selected.status}</span>
          </>
        ) : (
          <h2>No feature selected</h2>
        )}
      </div>
      {selected?.wait_until && new Date(selected.wait_until) > new Date() && (
        <p className="banner wait" role="status">
          Waiting out a usage limit: {selected.wait_reason}. Nothing needs you.
        </p>
      )}
      {selected?.wait_until && new Date(selected.wait_until) > new Date() && (
        <p className="banner wait" role="status">
          Waiting out a usage limit: {selected.wait_reason}. Nothing needs you.
        </p>
      )}
      {selected && <AttentionPanel feature={selected} />}
      {selected && <ControlBar feature={selected} tickets={tickets} />}
      {selected && <AddTicket feature={selected} />}
      {selected?.step === "spec_review" && (
        <Link className="banner" href={`/features/${selected.id}/spec`}>
          The Spec is waiting for your decision. Review it →
        </Link>
      )}
      {selected?.step === "imported" && (
        <p className="banner" role="status">
          These tickets were imported from files. Nothing runs until you start it.{" "}
          <button type="button" className="inline" onClick={async () => { await api.startImported(selected.id); await refresh(); }}>
            Start building
          </button>
        </p>
      )}
      {selected?.step === "pr_review" && (
        <Link className="banner" href={`/features/${selected.id}/pr`}>
          The pull request is ready for your review. Review it →
        </Link>
      )}
      {selected?.step === "pr_approved" && (
        <Link className="banner done" href={`/features/${selected.id}/pr`}>Approved. See the pull request →</Link>
      )}
      {selected?.step === "tickets_review" && (
        <Link className="banner" href={`/features/${selected.id}/tickets`}>
          The Ticket set is waiting for your decision. Review it →
        </Link>
      )}
      <div className="board" role="list">
        {COLUMNS.map(([key, label]) => (
          <section key={key} className="column" role="listitem" aria-label={label}>
            <h3>{label} <span className="count">{tickets.filter((t) => t.stage === key).length}</span></h3>
            {tickets.filter((t) => t.stage === key).map((t) => (
              <article key={t.id} className="card">
                <Link className="card-link" href={`/features/${selected?.id}/tickets/${t.seq}`}>
                  <strong>{t.system ? t.title : `#${t.seq} ${t.title}`}</strong>
                </Link>
                <span className="tags">
                  <span className="tag">{t.kind}</span>
                  {t.source && <span className="tag imported">imported</span>}
                  {t.route_profile && <span className="tag agent">{t.route_profile}</span>}
                  {t.risk !== "none" && <span className="tag risk">risk: {t.risk}</span>}
                  {t.blocked_by.length > 0 && <span className="tag">after {t.blocked_by.join(", ")}</span>}
                </span>
                {changeable && t.stage === "todo" && !t.system && selected && (
                  <TodoTicketActions key={`${t.id}-${t.title}-${t.body}`} featureId={selected.id} ticket={t} todo={todo}
                    onChange={() => setReload((n) => n + 1)} />
                )}
              </article>
            ))}
            {tickets.filter((t) => t.stage === key).length === 0 && <p className="empty">No tickets</p>}
          </section>
        ))}
      </div>
    </main>
  );
}

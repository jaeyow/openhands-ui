"use client";

import Link from "next/link";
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
  const { selected } = useFactory();
  return (
    <main>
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
      {selected?.step === "spec_review" && (
        <Link className="banner" href={`/features/${selected.id}/spec`}>
          The Spec is waiting for your decision. Review it →
        </Link>
      )}
      <div className="board" role="list">
        {COLUMNS.map(([key, label]) => (
          <section key={key} className="column" role="listitem" aria-label={label}>
            <h3>{label} <span className="count">0</span></h3>
            <p className="empty">No tickets</p>
          </section>
        ))}
      </div>
    </main>
  );
}

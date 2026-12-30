"use client";

import { useEffect, useState } from "react";
import { Activity, api, Changes, LogSection, Stats } from "@/lib/api";

function useLoad<T>(load: () => Promise<T>, every = 3000): T | null {
  const [value, setValue] = useState<T | null>(null);
  useEffect(() => {
    let stop = false;
    const run = () => load().then((v) => { if (!stop) setValue(v); }).catch(() => {});
    run();
    const t = setInterval(run, every);
    return () => { stop = true; clearInterval(t); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return value;
}

export function ActivityTab({ id, seq }: { id: number; seq: number }) {
  const items = useLoad<Activity[]>(() => api.activity(id, seq));
  if (!items) return <p className="hint">Loading…</p>;
  if (items.length === 0) return <p className="hint">Nothing has happened on this ticket yet.</p>;
  return (
    <ol className="timeline">
      {items.map((i, n) => (
        <li key={n} className={i.source}>
          <time>{i.ts.slice(11, 19)}</time>
          <div>
            <strong>{i.title}</strong>
            <span className="actor">{i.actor}</span>
            {i.detail && <pre>{i.detail}</pre>}
          </div>
        </li>
      ))}
    </ol>
  );
}

export function ChangesTab({ id, seq }: { id: number; seq: number }) {
  const c = useLoad<Changes>(() => api.changes(id, seq));
  if (!c) return <p className="hint">Loading…</p>;
  if (!c.available) return <p className="hint">There are no changes yet. They appear once an agent starts working on this ticket.</p>;
  return (
    <section>
      <h3>Commits</h3>
      <ul>{c.commits.map((x) => <li key={x.sha}><code>{x.sha}</code> {x.subject}</li>)}</ul>
      <h3>Files</h3>
      <ul>{c.files.map((f) => <li key={f.path}><span className={`tag st-${f.status}`}>{f.status}</span> {f.path}</li>)}</ul>
      <pre className="diff">
        {c.diff.split("\n").map((line, n) => (
          <span key={n} className={line.startsWith("+") && !line.startsWith("+++") ? "add" : line.startsWith("-") && !line.startsWith("---") ? "del" : line.startsWith("@@") ? "hunk" : ""}>
            {line + "\n"}
          </span>
        ))}
      </pre>
      {c.truncated && <p className="hint">The diff was cut short. See the full change on GitHub once the pull request exists.</p>}
    </section>
  );
}

export function StatsTab({ id, seq }: { id: number; seq: number }) {
  const s = useLoad<Stats>(() => api.stats(id, seq));
  if (!s) return <p className="hint">Loading…</p>;
  const fmt = (n: number) => n.toLocaleString("en-US");
  return (
    <section>
      <p className="meta">
        {s.runs.length} agent runs · {fmt(s.total.tokens)} tokens · ${s.total.cost_usd.toFixed(2)} · {Math.round(s.total.active_seconds)} s working · {s.failed_rounds} failed rounds
      </p>
      <div className="table-wrap">
        <table>
          <thead><tr><th>Role</th><th>Agent</th><th>Model</th><th>Status</th><th>Time</th><th>Tokens</th><th>Cost</th><th>Why this agent</th></tr></thead>
          <tbody>
            {s.runs.map((r) => (
              <tr key={r.id}>
                <td>{r.role}</td><td>{r.agent}</td><td>{r.model}</td><td>{r.status}</td>
                <td>{Math.round(r.active_seconds)} s</td>
                <td title={`prompt ${r.prompt_tokens}, output ${r.completion_tokens}, cache read ${r.cache_read_tokens}, cache write ${r.cache_write_tokens}`}>{fmt(r.tokens)}</td>
                <td>${r.cost_usd.toFixed(2)}</td><td>{r.why}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export function LogsTab({ id, seq }: { id: number; seq: number }) {
  const sections = useLoad<LogSection[]>(() => api.logs(id, seq), 5000);
  const [open, setOpen] = useState<Record<number, boolean>>({});
  if (!sections) return <p className="hint">Loading…</p>;
  if (sections.length === 0) return <p className="hint">No logs yet.</p>;
  return (
    <section>
      <p className="meta">Raw output, with secrets removed.</p>
      {sections.map((s, n) => (
        <div key={n} className="proof-text">
          <button type="button" className="proof-toggle" aria-expanded={!!open[n]} onClick={() => setOpen({ ...open, [n]: !open[n] })}>
            {s.title} <span>{open[n] ? "▾" : "▸"}</span>
          </button>
          {open[n] && <pre>{s.text}</pre>}
        </div>
      ))}
    </section>
  );
}

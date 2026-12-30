"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import ReactMarkdown from "react-markdown";
import { api, PrSummary } from "@/lib/api";
import DecisionBar from "@/components/DecisionBar";
import { useFactory } from "@/components/FactoryShell";

export default function PullRequestScreen() {
  const id = Number(useParams<{ id: string }>().id);
  const { features, refresh } = useFactory();
  const feature = features.find((f) => f.id === id);
  const [s, setS] = useState<PrSummary | null>(null);
  const [error, setError] = useState("");
  const [showSpec, setShowSpec] = useState(false);

  useEffect(() => {
    let stop = false;
    const load = () => api.pr(id).then((v) => { if (!stop) setS(v); }).catch(() => {});
    load();
    const t = setInterval(load, 4000);
    return () => { stop = true; clearInterval(t); };
  }, [id]);

  const waiting = s?.step === "pr_review";
  const previewUp = s?.preview && s.preview.status !== "stopped";

  async function restart() {
    setError("");
    try { setS(await api.restartPreview(id)); await refresh(); } catch (e) { setError(e instanceof Error ? e.message : "Could not start the preview"); }
  }

  return (
    <main className="screen">
      <p><Link href="/">← Board</Link></p>
      <h2>{s?.local ? "Finished feature" : `Pull request${s?.pr ? ` #${s.pr.number}` : ""}`}</h2>
      {!s && <p className="hint">Loading…</p>}
      {s && !s.pr && !s.local && <p className="hint">No pull request yet. The factory opens a draft once the whole feature has been checked.</p>}
      {s?.local && (
        <p className="meta">
          Running without GitHub. The finished feature is on branch <code>{s.local.branch}</code> of <code>{s.local.target}</code>{" "}
          (based on <code>{s.local.base}</code>). Look at it with git, try the preview below, then approve or send it back.
        </p>
      )}
      {s?.pr && (
        <p className="meta">
          {feature?.title} ·{" "}
          <span className={`chip ${s.pr.status === "ready" ? "active" : "waiting_on_me"}`}>{s.pr.status === "ready" ? "Ready for review (approved)" : "Draft"}</span>{" "}
          · <a href={s.pr.url} target="_blank" rel="noreferrer">Open on GitHub</a> · {s.pr.head} → {s.pr.base}
        </p>
      )}

      {s?.verification && (
        <p className={`verdict ${s.verification.verdict}`}>
          Whole-feature check: <strong>{s.verification.verdict.toUpperCase()}</strong> · {s.verification.notes}
          {s.check && <> · <Link href={`/features/${id}/tickets/${s.check.seq}?tab=proof`}>see the proof</Link></>}
        </p>
      )}

      {s && (
        <section className="doc">
          <h3>Try it</h3>
          {previewUp ? (
            <p>The finished feature is running: <a href={s.preview!.url} target="_blank" rel="noreferrer">{s.preview!.url}</a></p>
          ) : (
            <p>The preview is not running. {waiting && <button type="button" className="inline" onClick={restart}>Start it</button>}</p>
          )}
          {error && <p className="error-line" role="alert">{error}</p>}
        </section>
      )}

      {s && s.tickets.length > 0 && (
        <section className="doc">
          <h3>Tickets</h3>
          <ul>
            {s.tickets.map((t) => (
              <li key={t.seq}>
                <Link href={`/features/${id}/tickets/${t.seq}?tab=proof`}>#{t.seq} {t.title}</Link>{" "}
                <span className="tag">{t.stage}</span>{t.agent && <span className="tag agent">{t.agent}</span>}
              </li>
            ))}
          </ul>
        </section>
      )}

      {s && s.diff_stat && (
        <section className="doc">
          <h3>Changes</h3>
          <pre className="diff">{s.diff_stat}</pre>
        </section>
      )}

      {s?.spec && (
        <section className="doc">
          <button type="button" className="proof-toggle" aria-expanded={showSpec} onClick={() => setShowSpec(!showSpec)}>
            Spec <span>{showSpec ? "▾" : "▸"}</span>
          </button>
          {showSpec && <article><ReactMarkdown>{s.spec.markdown}</ReactMarkdown></article>}
        </section>
      )}

      {waiting && (
        <DecisionBar
          approveLabel={s?.local ? "Approve" : "Approve: mark ready"}
          onApprove={() => api.approvePr(id)}
          onSendBack={(reason) => api.sendBackPr(id, reason)}
        />
      )}
      {s?.local && s.step === "pr_approved" && (
        <p className="banner done">Approved. The feature stays on branch {s.local.branch}; merge it yourself with git.</p>
      )}
      {s?.pr?.status === "ready" && (
        <p className="banner">Approved. The pull request is marked ready on GitHub. Merging is up to you there.</p>
      )}
    </main>
  );
}

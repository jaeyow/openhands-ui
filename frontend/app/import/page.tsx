"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api } from "@/lib/api";
import { useFactory } from "@/components/FactoryShell";

export default function ImportScreen() {
  const router = useRouter();
  const { select, refresh } = useFactory();
  const [folder, setFolder] = useState("docs/tickets");
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ feature_id: number; created: number; updated: number; unchanged: number } | null>(null);
  const [error, setError] = useState("");

  async function go() {
    setBusy(true);
    setError("");
    try {
      const r = await api.importTickets(folder.trim(), title.trim());
      setResult(r);
      await refresh();
      select(r.feature_id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The import failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="screen">
      <p><Link href="/">← Board</Link></p>
      <h2>Import tickets from files</h2>
      <p className="meta">
        Loads ticket files (<code>NN-title.md</code>, the to-tickets format) as cards in To do, with their blockers and acceptance
        criteria. Importing again updates changed files and never creates duplicates or changes a card&apos;s progress. Nothing runs
        until you press Start building.
      </p>
      <div className="route-form">
        <label htmlFor="folder">Folder (below the server&apos;s import location)</label>
        <input id="folder" value={folder} onChange={(e) => setFolder(e.target.value)} />
        <label htmlFor="ititle">Name for the feature (optional)</label>
        <input id="ititle" value={title} onChange={(e) => setTitle(e.target.value)} />
        <button type="button" disabled={busy || !folder.trim()} onClick={go}>Import</button>
        {error && <p className="error-line" role="alert">{error}</p>}
        {result && (
          <p className="banner done" role="status">
            Imported: {result.created} new, {result.updated} updated, {result.unchanged} unchanged.{" "}
            <button type="button" className="inline" onClick={() => router.push("/")}>See the board</button>
          </p>
        )}
      </div>
    </main>
  );
}

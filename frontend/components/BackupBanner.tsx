"use client";

import { useEffect, useState } from "react";
import { api, BackupStatus } from "@/lib/api";

export default function BackupBanner() {
  const [status, setStatus] = useState<BackupStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let stop = false;
    const load = () => api.backups().then((b) => { if (!stop) setStatus(b.status); }).catch(() => {});
    load();
    const t = setInterval(load, 30000);
    return () => { stop = true; clearInterval(t); };
  }, []);

  if (!status || status.ok) return null;

  async function now() {
    setBusy(true);
    setError("");
    try {
      await api.backupNow();
      setStatus((await api.backups()).status);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The backup failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <p className="banner backup" role="status">
      Backup: {status.message}{" "}
      {status.configured && <button type="button" className="inline" disabled={busy} onClick={now}>Back up now</button>}
      {error && <span className="error-line"> {error}</span>}
    </p>
  );
}

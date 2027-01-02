"use client";

import { createContext, useCallback, useContext, useEffect, useState } from "react";
import Link from "next/link";
import { api, Feature, NeedsYou } from "@/lib/api";
import ChatDock from "./ChatDock";

type Ctx = {
  features: Feature[];
  needsYou: NeedsYou[];
  selected: Feature | null;
  select: (id: number | null) => void;
  refresh: () => Promise<void>;
};

const FactoryContext = createContext<Ctx | null>(null);

export function useFactory(): Ctx {
  const ctx = useContext(FactoryContext);
  if (!ctx) throw new Error("useFactory must be used inside FactoryShell");
  return ctx;
}

export default function FactoryShell({ children }: { children: React.ReactNode }) {
  const [features, setFeatures] = useState<Feature[]>([]);
  const [needsYou, setNeedsYou] = useState<NeedsYou[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(() => {
    if (typeof window === "undefined") return null;
    return Number(window.localStorage.getItem("selectedFeature")) || null;
  });

  const refresh = useCallback(async () => {
    try {
      const [f, n] = await Promise.all([api.features(), api.needsYou()]);
      setFeatures(f);
      setNeedsYou(n);
    } catch {
      /* the next poll retries */
    }
  }, []);

  useEffect(() => {
    let stop = false;
    const load = () => {
      api.features().then((f) => { if (!stop) setFeatures(f); }).catch(() => { /* retry next tick */ });
      api.needsYou().then((n) => { if (!stop) setNeedsYou(n); }).catch(() => { /* retry next tick */ });
    };
    load();
    const t = setInterval(load, 4000);
    return () => { stop = true; clearInterval(t); };
  }, []);

  const select = useCallback((id: number | null) => {
    setSelectedId(id);
    if (id) window.localStorage.setItem("selectedFeature", String(id));
    else window.localStorage.removeItem("selectedFeature");
  }, []);

  const selected = features.find((f) => f.id === selectedId) ?? null;

  return (
    <FactoryContext.Provider value={{ features, needsYou, selected, select, refresh }}>
      <header className="topbar">
        <h1><Link href="/">Software Factory</Link></h1>
        <Link className="navlink" href="/import">Import</Link>
        <Link className="navlink" href="/product">Add Product</Link>
        {needsYou.length > 0 && (
          <Link
            className="needs-you"
            href={{ tickets: "tickets", spec: "spec", pr: "pr" }[needsYou[0].kind] ? `/features/${needsYou[0].feature_id}/${({ tickets: "tickets", spec: "spec", pr: "pr" } as Record<string, string>)[needsYou[0].kind]}` : "/"}
            onClick={() => select(needsYou[0].feature_id)}
          >
            <span className="dot" aria-hidden /> Needs you · {needsYou.length}
            {needsYou[0].summary && <span className="needs-summary">{needsYou[0].summary}</span>}
          </Link>
        )}
        <label className="picker">
          <span className="sr">Feature</span>
          <select
            aria-label="Feature"
            value={selected?.id ?? ""}
            onChange={(e) => select(e.target.value ? Number(e.target.value) : null)}
          >
            <option value="">New feature…</option>
            {features.map((f) => (
              <option key={f.id} value={f.id}>{f.title}</option>
            ))}
          </select>
        </label>
      </header>
      <div className="content">{children}</div>
      <ChatDock />
    </FactoryContext.Provider>
  );
}

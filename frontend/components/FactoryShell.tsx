"use client";

import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api, Feature } from "@/lib/api";
import ChatDock from "./ChatDock";

type Ctx = {
  features: Feature[];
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
  const [selectedId, setSelectedId] = useState<number | null>(() => {
    if (typeof window === "undefined") return null;
    return Number(window.localStorage.getItem("selectedFeature")) || null;
  });

  const refresh = useCallback(async () => {
    try {
      setFeatures(await api.features());
    } catch {
      /* the next poll retries */
    }
  }, []);

  useEffect(() => {
    let stop = false;
    const load = () =>
      api.features().then((f) => { if (!stop) setFeatures(f); }).catch(() => { /* retry next tick */ });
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
    <FactoryContext.Provider value={{ features, selected, select, refresh }}>
      <header className="topbar">
        <h1>Software Factory</h1>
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

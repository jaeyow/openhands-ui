"use client";

import { useState } from "react";
import { api, ProofItem } from "@/lib/api";

const LABEL: Record<string, string> = { report: "Verifier report", test_output: "Build and test output", log: "Preview log" };

export default function TextProof({ item }: { item: ProofItem }) {
  const [text, setText] = useState<string | null>(null);
  const [open, setOpen] = useState(false);

  async function toggle() {
    const next = !open;
    setOpen(next);
    if (next && text === null) setText(await api.text(item.url));
  }

  return (
    <div className="proof-text">
      <button type="button" className="proof-toggle" onClick={toggle} aria-expanded={open}>
        {LABEL[item.kind] ?? item.name} <span>({item.name}) {open ? "▾" : "▸"}</span>
      </button>
      {open && <pre>{text ?? "Loading…"}</pre>}
    </div>
  );
}

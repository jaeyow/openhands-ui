"use client";

import { useEffect, useState } from "react";
import { api, Product } from "@/lib/api";

export default function CreateRepoForm() {
  const [product, setProduct] = useState<Product | null>(null);
  const [name, setName] = useState("");
  const [isPrivate, setIsPrivate] = useState(true);
  const [description, setDescription] = useState("");
  const [readme, setReadme] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [created, setCreated] = useState("");

  useEffect(() => {
    api.product().then(setProduct).catch(() => { /* shown as unknown */ });
  }, []);

  async function create() {
    setBusy(true);
    setError("");
    setCreated("");
    try {
      const files: Record<string, string> = readme.trim() ? { "README.md": readme } : {};
      const p = await api.createRepository(name.trim(), isPrivate, description.trim(), files);
      setProduct(p);
      setCreated(p.repo);
      setName("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "The repository could not be created");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="route-form">
      <p className="meta">
        Product now: <strong>{product ? `${product.repo} (${product.branch})` : "unknown"}</strong>
        {product?.source === "created" && " — created from this app"}
      </p>
      {product && !product.can_create && (
        <p className="banner wait" role="status">No GitHub token is configured, so a repository cannot be created.</p>
      )}
      <label htmlFor="repo-name">Product name</label>
      <input id="repo-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="my-new-product" />
      <label htmlFor="repo-desc">Description (optional)</label>
      <input id="repo-desc" value={description} onChange={(e) => setDescription(e.target.value)} />
      <label htmlFor="repo-readme">README text (optional; a short one is written if empty)</label>
      <textarea id="repo-readme" rows={4} value={readme} onChange={(e) => setReadme(e.target.value)} />
      <label>
        <input type="checkbox" checked={isPrivate} onChange={(e) => setIsPrivate(e.target.checked)} /> Private (GitHub repository)
      </label>
      <button type="button" disabled={busy || !name.trim() || product?.can_create === false} onClick={create}>
        Create the Product
      </button>
      {error && <p className="error-line" role="alert">{error}</p>}
      {created && <p className="banner done" role="status">Created {created}. It is now the Product.</p>}
    </div>
  );
}

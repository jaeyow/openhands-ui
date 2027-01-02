"use client";

import { useEffect, useState } from "react";
import { api, Commands, Inspection, Product, RepoInfo } from "@/lib/api";

const NO_COMMANDS: Commands = { install_command: "", build_command: "", test_command: "", run_command: "" };
const FIELDS: [keyof Commands, string][] = [
  ["install_command", "Install (runs first in every workspace)"],
  ["build_command", "Build"],
  ["test_command", "Test"],
  ["run_command", "Run (must listen on the PORT variable)"],
];

function CommandFields({ value, onChange }: { value: Commands; onChange: (c: Commands) => void }) {
  return (
    <>
      {FIELDS.map(([key, label]) => (
        <div key={key} className="route-form">
          <label htmlFor={`cmd-${key}`}>{label}</label>
          <input id={`cmd-${key}`} value={value[key]} onChange={(e) => onChange({ ...value, [key]: e.target.value })} />
        </div>
      ))}
    </>
  );
}

export default function AddProduct() {
  const [mode, setMode] = useState<"existing" | "new">("existing");
  const [products, setProducts] = useState<Product[]>([]);
  const [repos, setRepos] = useState<RepoInfo[]>([]);
  const [reposError, setReposError] = useState("");
  const [repo, setRepo] = useState("");
  const [branch, setBranch] = useState("");
  const [looked, setLooked] = useState<Inspection | null>(null);
  const [commands, setCommands] = useState<Commands>(NO_COMMANDS);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [isPrivate, setIsPrivate] = useState(true);
  const [stack, setStack] = useState("none");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [added, setAdded] = useState("");

  const refresh = () => api.products().then(setProducts).catch(() => {});
  useEffect(() => {
    refresh();
    api.githubRepos().then(setRepos).catch((e) => setReposError(e instanceof Error ? e.message : "Could not list repositories"));
  }, []);

  async function run(work: () => Promise<void>) {
    setBusy(true);
    setError("");
    setAdded("");
    try {
      await work();
    } catch (e) {
      setError(e instanceof Error ? e.message : "That did not work");
    } finally {
      setBusy(false);
    }
  }

  const look = () => run(async () => {
    const found = await api.inspectRepo(repo.trim(), branch.trim());
    setLooked(found);
    setBranch(found.branch);
    setCommands({ install_command: found.suggested.install_command, build_command: found.suggested.build_command,
                  test_command: found.suggested.test_command, run_command: found.suggested.run_command });
  });

  const addExisting = () => run(async () => {
    if (!looked) return;
    const p = await api.addProduct({ repo: looked.repo, branch: branch.trim() || looked.default_branch,
                                     clone_url: looked.clone_url, private: looked.private, ...commands });
    setAdded(p.repo);
    setLooked(null);
    setRepo("");
    setBranch("");
    await refresh();
  });

  const create = () => run(async () => {
    const p = await api.newRepository(name.trim(), isPrivate, description.trim(), stack);
    setAdded(p.repo);
    setName("");
    setDescription("");
    await refresh();
  });

  return (
    <div className="route-form">
      <p className="meta">
        Products: {products.length ? products.map((p) => `${p.repo} (${p.branch})`).join(", ") : "none yet"}
      </p>
      <div role="tablist">
        <button type="button" role="tab" aria-selected={mode === "existing"} onClick={() => setMode("existing")}>
          Use an existing repository
        </button>
        <button type="button" role="tab" aria-selected={mode === "new"} onClick={() => setMode("new")}>
          Create a new repository
        </button>
      </div>

      {mode === "existing" ? (
        <>
          <label htmlFor="pick-repo">Pick one of your repositories</label>
          <select id="pick-repo" value={repo} onChange={(e) => { setRepo(e.target.value); setLooked(null);
              setBranch(repos.find((r) => r.full_name === e.target.value)?.default_branch ?? ""); }}>
            <option value="">Choose…</option>
            {repos.filter((r) => !products.some((p) => p.repo === r.full_name)).map((r) => (
              <option key={r.full_name} value={r.full_name}>{r.full_name}{r.private ? " (private)" : ""}</option>
            ))}
          </select>
          {reposError && <p className="meta">{reposError}. You can still type owner/name below.</p>}
          <label htmlFor="type-repo">Or type owner/name</label>
          <input id="type-repo" value={repo} onChange={(e) => { setRepo(e.target.value); setLooked(null); }} placeholder="owner/name" />
          <label htmlFor="branch">Branch features are built from</label>
          <input id="branch" value={branch} onChange={(e) => setBranch(e.target.value)} placeholder="the repository's default branch" />
          <button type="button" disabled={busy || !repo.trim()} onClick={look}>Look at it</button>
          {looked && (
            <>
              {looked.branch_ok
                ? <p className="banner done" role="status">Branch {branch} has commits. Suggested commands ({looked.suggested.stack}) are below; change them if they are wrong.</p>
                : <p className="banner wait" role="status">Branch {branch} has no commit the factory can see. Add a first commit on GitHub, or pick another branch.</p>}
              <CommandFields value={commands} onChange={setCommands} />
              <button type="button" disabled={busy || !looked.branch_ok} onClick={addExisting}>Add as a Product</button>
            </>
          )}
        </>
      ) : (
        <>
          <label htmlFor="repo-name">Repository name</label>
          <input id="repo-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="my-new-product" />
          <label htmlFor="repo-desc">Description (optional)</label>
          <input id="repo-desc" value={description} onChange={(e) => setDescription(e.target.value)} />
          <label htmlFor="stack">Stack (suggests the build, test and run commands)</label>
          <select id="stack" value={stack} onChange={(e) => setStack(e.target.value)}>
            <option value="none">Not sure yet</option>
            <option value="node">Node (npm)</option>
            <option value="python">Python</option>
          </select>
          <label>
            <input type="checkbox" checked={isPrivate} onChange={(e) => setIsPrivate(e.target.checked)} /> Private
          </label>
          <p className="meta">A first commit with a README is made so features can branch from it. Ask for the project skeleton and its tests in your first feature.</p>
          <button type="button" disabled={busy || !name.trim()} onClick={create}>Create and add as a Product</button>
        </>
      )}
      {error && <p className="error-line" role="alert">{error}</p>}
      {added && <p className="banner done" role="status">{added} is now a Product. Start a feature on it from the board.</p>}
    </div>
  );
}

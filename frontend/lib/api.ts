export type Attention = { kind: string; ticket: number | null; message: string; options: string[]; cap?: string };
export type Feature = { id: number; title: string; status: string; step: string; created_at: string; pause_state: string | null; attention: Attention | null; wait_until: string | null; wait_reason: string | null };
export type ChatMessage = { id: number; ts: string; from: string; kind: string; text: string };
export type Spec = { id: number; feature_id: number; version: number; title: string; markdown: string; status: string };
export type NeedsYou = { feature_id: number; title: string; kind: string; step: string; summary: string; attention: string | null };
export type PlannedTicket = { seq: number; title: string; blocked_by: number[]; kind: string; risk: string; what_to_build: string; acceptance: string[] };
export type TicketSet = { id: number; version: number; status: string; tickets: PlannedTicket[] };
export type Ticket = { id: number; seq: number; title: string; body: string; stage: string; blocked_by: number[]; kind: string; risk: string; acceptance: string[]; route_profile: string | null; route_reason: string | null; route_override: string | null; route_override_reason: string | null; size: string; clarity: string; system: string | null; source: string | null };
export type ProofItem = { id: number; kind: "screenshot" | "report" | "log" | "test_output"; name: string; url: string };
export type Proof = {
  ticket: { seq: number; title: string; stage: string };
  preview: { status: string; port: number; url: string } | null;
  verdict: { verdict: string; notes: string } | null;
  items: ProofItem[];
};
export type Activity = { ts: string; source: "factory" | "agent"; actor: string; title: string; detail: string };
export type Changes = { available: boolean; commits: { sha: string; subject: string }[]; files: { status: string; path: string }[]; stat: string; diff: string; truncated: boolean };
export type StatRun = { id: number; role: string; agent: string; model: string; status: string; active_seconds: number; prompt_tokens: number; completion_tokens: number; cache_read_tokens: number; cache_write_tokens: number; tokens: number; cost_usd: number; why: string };
export type Stats = { runs: StatRun[]; total: { tokens: number; cost_usd: number; active_seconds: number }; failed_rounds: number; stage: string };
export type LogSection = { title: string; text: string };
export type PrSummary = {
  pr: { number: number; url: string; status: "draft" | "ready"; head: string; base: string } | null;
  local: { branch: string; base: string; target: string } | null;
  step: string; status: string;
  spec: { title: string; markdown: string } | null;
  tickets: { seq: number; title: string; stage: string; agent: string | null; proof: boolean }[];
  diff_stat: string; commits: string[];
  check: { seq: number } | null;
  verification: { verdict: string; notes: string } | null;
  preview: { status: string; port: number; url: string } | null;
};
export type PrFeedback = {
  checks: { key: string; name: string; state: "passing" | "failing" | "running"; conclusion: string | null; url: string; summary: string }[];
  comments: { key: string; kind: "review" | "inline" | "issue"; author: string; path: string | null; url: string; body: string }[];
  error: string | null;
};
export type BackupStatus = { configured: boolean; ok: boolean; last_ok?: string | null; message: string };
export type Commands = { install_command: string; build_command: string; test_command: string; run_command: string };
export type Product = Commands & {
  id: number; name: string; repo: string; branch: string; clone_url: string; push_url: string;
  pull_requests: "github" | "none"; private: boolean | null; archived_at: string | null; created_at: string;
};
export type RepoInfo = { full_name: string; default_branch: string; private: boolean; description: string };
export type Inspection = {
  repo: string; private: boolean; default_branch: string; branch: string; clone_url: string; branch_ok: boolean;
  suggested: Commands & { stack: string };
};
export type Chat = { messages: ChatMessage[]; pending: boolean };

async function json<T>(r: Response): Promise<T> {
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail ?? detail; } catch {}
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return r.json() as Promise<T>;
}

const post = (url: string, body?: unknown) =>
  fetch(url, { method: "POST", headers: { "content-type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });

const act = (url: string, body?: unknown) => post(url, body).then((r) => json<Feature>(r));

const tab = <T,>(id: number, seq: number, name: string) =>
  fetch(`/api/features/${id}/tickets/${seq}/${name}`, { cache: "no-store" }).then((r) => json<T>(r));

const send = (method: string, url: string, body?: unknown) =>
  fetch(url, { method, headers: { "content-type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });

export const api = {
  editTicket: (id: number, seq: number, t: { title: string; what_to_build: string; acceptance: string[]; blocked_by: number[] }) =>
    send("PUT", `/api/features/${id}/tickets/${seq}`, t).then((r) => json<Ticket>(r)),
  deleteTicket: (id: number, seq: number) => send("DELETE", `/api/features/${id}/tickets/${seq}`).then((r) => json<Feature>(r)),
  reorderTickets: (id: number, order: number[]) =>
    send("POST", `/api/features/${id}/tickets/reorder`, { order }).then((r) => json<Ticket[]>(r)),
  addTicket: (id: number, t: { title: string; what_to_build: string; acceptance: string[]; kind: string; blocked_by: number[] }) =>
    post(`/api/features/${id}/tickets`, t).then((r) => json<Ticket>(r)),
  products: (includeArchived = false) =>
    fetch(`/api/products${includeArchived ? "?include_archived=true" : ""}`, { cache: "no-store" }).then((r) => json<Product[]>(r)),
  addProduct: (p: Partial<Product> & { repo: string }) => post("/api/products", p).then((r) => json<Product>(r)),
  editProduct: (id: number, patch: Partial<Product>) => send("PATCH", `/api/products/${id}`, patch).then((r) => json<Product>(r)),
  archiveProduct: (id: number) => post(`/api/products/${id}/archive`).then((r) => json<Product>(r)),
  githubRepos: () => fetch("/api/github/repositories", { cache: "no-store" }).then((r) => json<RepoInfo[]>(r)),
  inspectRepo: (repo: string, branch: string) =>
    post("/api/products/inspect", { repo, branch: branch || null }).then((r) => json<Inspection>(r)),
  newRepository: (name: string, isPrivate: boolean, description: string, stack: string) =>
    post("/api/products/new-repository", { name, private: isPrivate, description, stack }).then((r) => json<Product>(r)),
  importTickets: (folder: string, title: string) =>
    post("/api/import/tickets", { folder, title: title || undefined }).then((r) => json<{ feature_id: number; created: number; updated: number; unchanged: number; tickets: number }>(r)),
  startImported: (id: number) => post(`/api/features/${id}/start`).then((r) => json<Feature>(r)),
  backups: () => fetch("/api/backups", { cache: "no-store" }).then((r) => json<{ status: BackupStatus }>(r)),
  backupNow: () => post("/api/backups/run").then((r) => (r.ok ? undefined : json<never>(r))),
  pr: (id: number) => fetch(`/api/features/${id}/pr`, { cache: "no-store" }).then((r) => json<PrSummary>(r)),
  prFeedback: (id: number) => fetch(`/api/features/${id}/pr/feedback`, { cache: "no-store" }).then((r) => json<PrFeedback>(r)),
  feedbackTicket: (id: number, item: string) => post(`/api/features/${id}/pr/feedback-ticket`, { item }).then((r) => json<Ticket>(r)),
  approvePr: (id: number) => act(`/api/features/${id}/pr/approve`),
  sendBackPr: (id: number, reason: string) => act(`/api/features/${id}/pr/send-back`, { reason }),
  restartPreview: (id: number) => post(`/api/features/${id}/pr/preview`).then((r) => json<PrSummary>(r)),
  retryPublish: (id: number) => act(`/api/features/${id}/pr/retry-publish`),
  replan: (id: number) => act(`/api/features/${id}/replan`),
  activity: (id: number, seq: number) => tab<Activity[]>(id, seq, "activity"),
  changes: (id: number, seq: number) => tab<Changes>(id, seq, "changes"),
  stats: (id: number, seq: number) => tab<Stats>(id, seq, "stats"),
  logs: (id: number, seq: number) => tab<LogSection[]>(id, seq, "logs"),
  pause: (id: number) => act(`/api/features/${id}/pause`),
  resume: (id: number) => act(`/api/features/${id}/resume`),
  cancelTicket: (id: number, seq: number) => act(`/api/features/${id}/tickets/${seq}/cancel`),
  abandon: (id: number, reason: string) => act(`/api/features/${id}/abandon`, { reason }),
  raiseCap: (id: number) => act(`/api/features/${id}/caps/raise`),
  retryTicket: (id: number, seq: number) => act(`/api/features/${id}/tickets/${seq}/retry`),
  setRoute: (id: number, seq: number, profile: string | null, reason: string) =>
    fetch(`/api/features/${id}/tickets/${seq}/route`, { method: "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify({ profile, reason }) })
      .then((r) => json<{ profile: string | null; applies: string }>(r)),
  proof: (id: number, seq: number) => fetch(`/api/features/${id}/tickets/${seq}/proof`, { cache: "no-store" }).then((r) => json<Proof>(r)),
  text: (url: string) => fetch(url, { cache: "no-store" }).then((r) => r.text()),
  ticketSet: (id: number) => fetch(`/api/features/${id}/ticket-set`, { cache: "no-store" }).then((r) => json<TicketSet>(r)),
  approveTicketSet: (id: number) => post(`/api/features/${id}/ticket-set/approve`).then((r) => json<Feature>(r)),
  sendBackTicketSet: (id: number, reason: string) => post(`/api/features/${id}/ticket-set/send-back`, { reason }).then((r) => json<Feature>(r)),
  tickets: (id: number, system = false) => fetch(`/api/features/${id}/tickets${system ? "?system=true" : ""}`, { cache: "no-store" }).then((r) => json<Ticket[]>(r)),
  needsYou: () => fetch("/api/needs-you", { cache: "no-store" }).then((r) => json<NeedsYou[]>(r)),
  spec: (id: number) => fetch(`/api/features/${id}/spec`, { cache: "no-store" }).then((r) => json<Spec>(r)),
  approveSpec: (id: number) => post(`/api/features/${id}/spec/approve`).then((r) => json<Feature>(r)),
  sendBackSpec: (id: number, reason: string) => post(`/api/features/${id}/spec/send-back`, { reason }).then((r) => json<Feature>(r)),
  features: () => fetch("/api/features", { cache: "no-store" }).then((r) => json<Feature[]>(r)),
  chat: (id: number) => fetch(`/api/features/${id}/chat`, { cache: "no-store" }).then((r) => json<Chat>(r)),
  createFeature: (idea: string) =>
    fetch("/api/features", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ idea }) })
      .then((r) => json<Feature>(r)),
  send: (id: number, text: string) =>
    fetch(`/api/features/${id}/messages`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ text }) })
      .then((r) => (r.ok ? undefined : json<never>(r))),
};

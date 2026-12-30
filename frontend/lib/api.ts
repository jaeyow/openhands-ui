export type Attention = { kind: string; ticket: number | null; message: string; options: string[]; cap?: string };
export type Feature = { id: number; title: string; status: string; step: string; created_at: string; pause_state: string | null; attention: Attention | null };
export type ChatMessage = { id: number; ts: string; from: string; kind: string; text: string };
export type Spec = { id: number; feature_id: number; version: number; title: string; markdown: string; status: string };
export type NeedsYou = { feature_id: number; title: string; kind: string; step: string; summary: string; attention: string | null };
export type PlannedTicket = { seq: number; title: string; blocked_by: number[]; kind: string; risk: string; what_to_build: string; acceptance: string[] };
export type TicketSet = { id: number; version: number; status: string; tickets: PlannedTicket[] };
export type Ticket = { id: number; seq: number; title: string; body: string; stage: string; blocked_by: number[]; kind: string; risk: string; acceptance: string[]; route_profile: string | null; route_reason: string | null; route_override: string | null; route_override_reason: string | null; size: string; clarity: string };
export type ProofItem = { id: number; kind: "screenshot" | "report" | "log" | "test_output"; name: string; url: string };
export type Proof = {
  ticket: { seq: number; title: string; stage: string };
  preview: { status: string; port: number; url: string } | null;
  verdict: { verdict: string; notes: string } | null;
  items: ProofItem[];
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

export const api = {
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
  tickets: (id: number) => fetch(`/api/features/${id}/tickets`, { cache: "no-store" }).then((r) => json<Ticket[]>(r)),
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

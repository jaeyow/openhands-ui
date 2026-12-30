export type Feature = { id: number; title: string; status: string; step: string; created_at: string };
export type ChatMessage = { id: number; ts: string; from: string; kind: string; text: string };
export type Chat = { messages: ChatMessage[]; pending: boolean };

async function json<T>(r: Response): Promise<T> {
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail ?? detail; } catch {}
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return r.json() as Promise<T>;
}

export const api = {
  features: () => fetch("/api/features", { cache: "no-store" }).then((r) => json<Feature[]>(r)),
  chat: (id: number) => fetch(`/api/features/${id}/chat`, { cache: "no-store" }).then((r) => json<Chat>(r)),
  createFeature: (idea: string) =>
    fetch("/api/features", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ idea }) })
      .then((r) => json<Feature>(r)),
  send: (id: number, text: string) =>
    fetch(`/api/features/${id}/messages`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ text }) })
      .then((r) => (r.ok ? undefined : json<never>(r))),
};

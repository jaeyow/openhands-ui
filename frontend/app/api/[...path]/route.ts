// Proxies /api/* to the backend. The backend address is read at request time so the same
// image works in any deployment.
export const dynamic = "force-dynamic";

async function proxy(req: Request, ctx: { params: Promise<{ path: string[] }> }) {
  const backend = process.env.BACKEND_URL ?? "http://localhost:8000";
  const { path } = await ctx.params;
  const url = new URL(req.url);
  const target = `${backend}/api/${path.join("/")}${url.search}`;
  const headers = new Headers(req.headers);
  headers.set("x-factory-public-host", req.headers.get("host") ?? "");  // for the backend's cross-site check
  headers.delete("host");
  const init: RequestInit & { duplex?: "half" } = {
    method: req.method,
    headers,
    body: ["GET", "HEAD"].includes(req.method) ? undefined : req.body,
    duplex: "half",
    cache: "no-store",
  };
  try {
    return await fetch(target, init);
  } catch {
    return Response.json({ detail: "backend unreachable" }, { status: 502 });
  }
}

export { proxy as GET, proxy as POST, proxy as PUT, proxy as PATCH, proxy as DELETE };

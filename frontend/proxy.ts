// Only the owner's tailnet gets in (ADR 0005). Tailscale adds the caller's identity to each request it forwards.
// In the compose setup the frontend has no published port, so Tailscale is the only way to reach it; this check
// is the second lock. Switch it on with FACTORY_REQUIRE_TAILNET=true; FACTORY_TAILNET_ALLOWED_LOGINS narrows it.
import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

export function proxy(request: NextRequest) {
  if (process.env.FACTORY_REQUIRE_TAILNET !== "true") return NextResponse.next();
  const login = request.headers.get("tailscale-user-login");
  const allowed = (process.env.FACTORY_TAILNET_ALLOWED_LOGINS ?? "")
    .split(",").map((x) => x.trim().toLowerCase()).filter(Boolean);
  const ok = !!login && (allowed.length === 0 || allowed.includes(login.toLowerCase()));
  // The bare health check passes so the container can be monitored; the backend reveals nothing to strangers.
  if (ok || request.nextUrl.pathname === "/api/health") return NextResponse.next();
  return new NextResponse("This app is only reachable over the owner's tailnet.\n", {
    status: 403,
    headers: { "content-type": "text/plain; charset=utf-8" },
  });
}

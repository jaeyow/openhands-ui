export const dynamic = "force-dynamic";

type Health = {
  status: string;
  product: { repo: string; branch: string };
  engine: { reachable: boolean };
};

async function getHealth(): Promise<Health | null> {
  const backend = process.env.BACKEND_URL ?? "http://localhost:8000";
  try {
    const r = await fetch(`${backend}/api/health`, { cache: "no-store" });
    return r.ok ? ((await r.json()) as Health) : null;
  } catch {
    return null;
  }
}

export default async function Home() {
  const health = await getHealth();
  return (
    <main style={{ maxWidth: 640, margin: "0 auto", padding: "2rem 1rem" }}>
      <h1 style={{ fontSize: "1.75rem" }}>Software Factory</h1>
      <section aria-label="Health" style={{ marginTop: "1.5rem", fontSize: "1.1rem", lineHeight: 2 }}>
        {health ? (
          <>
            <p>Backend: <strong data-testid="backend-status">{health.status}</strong></p>
            <p>Product: <strong>{health.product.repo}</strong> ({health.product.branch})</p>
            <p>
              Agent engine:{" "}
              <strong data-testid="engine-status">
                {health.engine.reachable ? "reachable" : "not reachable"}
              </strong>
            </p>
          </>
        ) : (
          <p>Backend: <strong data-testid="backend-status">unreachable</strong></p>
        )}
      </section>
    </main>
  );
}

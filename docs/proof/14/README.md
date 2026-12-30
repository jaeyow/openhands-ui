# Ticket 14 proof

| Criterion | Result |
|---|---|
| App reachable at the tailnet HTTPS address and not on any public interface | **Not run here** (the build sandbox has no Docker daemon and no Tailscale). What is proven: `compose-config.txt` (`docker compose config` on the real files): in the production configuration the frontend and backend publish **no port**, and the `tailscale` container is the only way in; `tailscale/serve.json` is generated for the app (443) and the 50 preview ports. Ticket 16 must prove the real address. |
| Requests from other networks are refused (test) | Backend: `pytest-tailnet.txt` (15 tests: no identity header = 403 on every path, allow-list, empty header, health check reveals nothing). Frontend, run for real with `next start`: `frontend-lock.txt` (no header or a stranger = 403 for pages, manifest, icons and API; the owner = 200). |
| Manifest and icons allow home-screen install | `pwa-check.txt`: 16 checks pass (manifest linked and served, `display: standalone`, real 192 and 512 PNG icons, a maskable icon, a 180x180 apple-touch-icon, the full-screen and title tags for Safari). **Actually adding it to an iPad's home screen was not done** (needs the real server and an iPad). |
| Tailscale auth key and tailnet name come from config | `.env.example`: `TS_AUTHKEY`, `FACTORY_TAILNET_NAME` (also derives the https preview address, tested), `FACTORY_TAILSCALE_HOSTNAME`, `FACTORY_TAILNET_ALLOWED_LOGINS` |
| Screenshot of the installed app on an iPad-sized viewport | `01-ipad-portrait.png`, `02-ipad-landscape.png` (iPad-sized browser captures through the lock; display-mode "standalone" cannot be emulated in this headless browser, so these are not captures of an installed app); `03-stranger-gets-403.png` |

How the lock works, and its limit: the compose network has no published port, so the Tailscale container is the only door; Tailscale adds the caller's login to forwarded requests (`Tailscale-User-Login`), and both the backend and the frontend refuse a request without it. Someone who could reach the frontend container *directly* (not through Tailscale) could forge that header, which is why the network isolation, not the header, is the real lock; do not publish the frontend port in production.

Untested here, by necessity: the Tailscale container itself (image, `TS_SERVE_CONFIG` syntax, userspace networking), HTTPS certificates, and iOS install behaviour.
Also: the CI workflow now starts the app services without Tailscale, and builds the agent image, on x86 and ARM64.

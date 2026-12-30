# Ticket 01 proof

| Criterion | Result |
|---|---|
| Compose starts the factory and the health page loads | **Not proven here.** The build sandbox cannot run containers (mount/unshare denied). The backend and frontend were run directly instead: `health.json`, `health-ipad-portrait.png`. Compose is staged to be proven by CI (`.github/workflows/ci.yml`). |
| Config from file/environment; missing value fails clearly | Proven: `pytest.txt` (4 config tests) |
| API test with fake engine passes | Proven: `pytest.txt` (2 health tests) |
| Images build for ARM64 and x86 | **Not proven here.** Needs the CI workflow installed (token lacks `workflow` scope). Dockerfiles use multi-arch base images. |
| README documents run and test | Done |

Also: lint, type check and production build of the frontend pass (`frontend-checks.txt`).
Bug found and fixed while testing: the frontend proxy baked the backend address in at build time; it now reads it at request time.

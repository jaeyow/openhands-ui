# Security review

Scope: every file on every PR branch (all history), and the application code. Done before merging, because the repository is public.

## 1. Secrets and files that should not be in the repository

| Check | Result |
|---|---|
| Real secrets in any commit on any branch | **None.** I searched the full history for the exact values of the Claude token, the GitHub token, the Tailscale auth key and the test SSH keys (and for a trailing fragment of each, in case one was cut off in a log). No match. |
| Secret-shaped strings | Only obviously fake test values (`ghp_abcdefghij...`) used to prove that redaction works. |
| Files that must not be committed | **None.** Across 304 paths on all branches: no `node_modules`, virtual environments, build output, databases, caches, private keys, `known_hosts`, or `.env` files. The only env file is `.env.example` (empty or placeholder values). Only the two lock files (`uv.lock`, `package-lock.json`), which belong in the repository. |
| `.gitignore` | Now also ignores `*.pem`, `*.key`, `id_rsa*`, `id_ed25519*`, `secrets/`, `*.p12`, `known_hosts` and backup staging folders. |
| Personal data | Commit author is GitHub's privacy-safe no-reply address. Email addresses in the text are examples (`owner@example.com`). The text names your private repo `jaeyow/factory-sandbox`, so its existence is public (the contents are not). |
| Machine details | `/home/openhands/...` paths appear in 5 files (proof output and `docker-compose.yml`'s volume comment); harmless. |
| Large files | One 5.7 MB screenshot of a raw log (`docs/proof/11/06-logs.png`). It shows ordinary agent activity, no secrets. It stays in git history even if deleted; rewriting history was not worth it. |
| Dependencies | `npm audit` (production): 0 vulnerabilities. `pip-audit`: no known vulnerabilities. |
| Dangerous code patterns | No `eval`, `pickle`, `shell=True`, `os.system`, raw HTML injection in the frontend. SQL is parameterised (the few f-strings in SQL use fixed table and field names). |

## 2. Weaknesses found in the code, all fixed on this branch (each has a test that failed before the fix)

1. **Agent-planted code could run inside the factory (most serious).** The factory runs `git` in clones that agents can write to. An agent could plant a command in a clone's `.git/config` (`core.fsmonitor`, filters, `diff.external`, credential helper, aliases), in its hooks (`pre-push`, `post-checkout`, ...) or in `.git/info/attributes`, so git would run it later, inside the container that holds the GitHub token and the database. That would have broken the sandbox boundary (ADR 0004). Proven with a test that planted all of these: the planted command ran during `git push` and during integration.
   *Fix:* before git touches a repository, its config is rewritten to a minimal known-good one (only the remote URL survives), hooks and attribute overrides are removed, and a `.git` that is a file or link is refused; every git command also runs with hooks, fsmonitor, pager, credential helpers and external diff forced off; diffs use `--no-ext-diff --no-textconv`.
2. **The GitHub token was visible on the command line and written to git config.** It was embedded in the URL of `git clone` and `git push` (readable by every process on the machine, and a hook would have received it). *Fix:* the token is passed in an environment variable as a one-command HTTP header, only to `github.com`, and is never in the URL, the arguments or any config; error messages scrub it.
3. **Cross-site request forgery.** Approval needs only your tailnet position, so a web page open in the same browser could have fired bodyless POSTs (approve a PR, abandon a feature, raise a cap, run a backup) at the app. *Fix:* state-changing requests carrying a foreign `Origin` or `Sec-Fetch-Site` are refused; the app's own screens, `curl` and tests (no Origin) work. This also stops a previewed product, which is agent-written code served from the same host on another port, from calling the factory.
4. **A forged verdict.** A Developer could plant a fake `<factory-action ... verdict="approve">` block in code; a Reviewer that quotes it puts it early in its reply, and the first block used to win. *Fix:* only the last block counts, and only if the reply ends with it.
5. **Unneeded power exposed.** `/api/engine/*` can start an agent with any prompt in any folder. *Fix:* off by default (`FACTORY_ENABLE_DIAGNOSTICS=true` to use it).
6. **CI had default token permissions.** *Fix:* `permissions: contents: read`.

Checked for real against GitHub (your private sandbox repo): a clone and a push using the header-based token work; the token is not written to the repository's config; a wrong token is refused and not echoed. A throwaway branch used for the check was deleted.

Tests: `backend/tests/test_security.py` (18) plus the whole suite (298 passing).

## 3. Residual risks (not fixed; know them)

- **Git in agent-writable repositories is hardened, not eliminated.** The strongest design runs every git command that touches an agent-writable clone inside the sandbox. That is a larger change, left for later.
- **The identity header is a second lock, not the first.** Anyone who can reach the frontend container directly (not through Tailscale) could forge `Tailscale-User-Login`. The real lock is that the compose setup publishes no port. Do not publish the frontend port in production.
- **The agent container shares workspaces with the factory.** The factory reads files agents write (proof, logs); text is redacted on the way out, images are served as-is.
- **Containers run as root** (the backend image has no `USER`). Add a non-root user before exposing this anywhere important.
- **`.env` is passed whole to the backend container**, including values only other services need. Split it if you want least privilege.
- **Image tags are `latest`** (Tailscale, the OpenHands agent server), which is convenient but unpinned.
- **No rate limiting or audit login** beyond the event log: one trusted user by design.
- **Agents themselves are untrusted code runners with internet access**, and hold the Claude token. A compromised agent can use that token; limit its scope and spend on the Anthropic side.
- Not verified here: the Docker images, the Tailscale container and the compose network isolation (no Docker daemon in this sandbox).

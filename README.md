# openhands-ui: the software factory

A web app that takes one feature at a time from idea to a draft pull request using AI agents.
**New here? Start with [`docs/getting-started.md`](docs/getting-started.md)**: run it on one machine against a local git repository, then switch to GitHub. See also `docs/spec.md`, `GLOSSARY.md`, `docs/adr/`, `docs/final-report.md` and `docs/security-review.md`.

## Run

```bash
cp .env.example .env      # edit the product repo, commands and agent server address
docker compose up -d --build
```

Open `http://<server>:3000`. Settings come from `FACTORY_*` environment variables, or from a YAML
file named by `FACTORY_CONFIG_FILE` (environment wins). A missing required value stops startup with a message naming it.

## Develop and test

```bash
cd backend && uv sync && uv run pytest        # tests go through the HTTP API with a fake agent engine
cd frontend && npm ci && npm run lint && npx tsc --noEmit && npm run build
```

## Images for ARM64 and x86

```bash
docker buildx build --platform linux/arm64,linux/amd64 ./backend
docker buildx build --platform linux/arm64,linux/amd64 ./frontend
```
(Building a non-native architecture needs QEMU emulation: `docker run --privileged --rm tonistiigi/binfmt --install all`.)

## Crash and reboot recovery

The factory is built so that killing it at any moment, or rebooting the server, loses and repeats nothing:

- Compose restarts every service automatically (`restart: unless-stopped`); enable the Docker service at boot.
- Every agent run is given an id that the factory chooses and stores, with its prompt, before the agent server is
  asked to start it. After a crash, a run the server never heard of is started again with the same id; starting twice
  with one id does nothing.
- Messages to agents are recorded before they are sent and sent again only if the agent's history shows they never arrived.
- Verdicts, failed rounds, escalations and integration are replay-safe: each is checked against the recorded events first.
- Clones are made beside their final place and renamed in, so a half-made clone is never mistaken for a real one.
- On start, the factory stops sandbox processes whose records are in doubt (previews) and forgets previews that died in a reboot.
- An agent that is idle or paused while its feature is active (for example after the agent server restarted) is resumed after
  `FACTORY_STALL_RESUME_SECONDS`; one that is "running" but silent for `FACTORY_STALL_SILENT_MINUTES` is interrupted and resumed.

Tests: `backend/tests/test_crash_recovery.py` kills the factory at 33 different engine calls, before and after each.

## Reaching it from your iPad (tailnet only)

The compose setup publishes no port on the server. A `tailscale` container joins your tailnet as the device
`factory` and serves the app over HTTPS at `https://factory.<your-tailnet>.ts.net/` (previews on `:3800`-`:3849`).
The app also refuses any request that does not carry Tailscale's identity header (`FACTORY_REQUIRE_TAILNET=true`),
and `FACTORY_TAILNET_ALLOWED_LOGINS` can narrow it to named logins.

1. In the Tailscale admin console enable **MagicDNS** and **HTTPS certificates**, and create an auth key.
2. Put `TS_AUTHKEY`, `FACTORY_TAILNET_NAME` (and optionally the allowed login) in `.env`.
3. `docker compose up -d --build`. On the iPad, open the address in Safari, then Share > **Add to Home Screen**:
   it opens full screen as "Factory".

If you change the preview ports, regenerate the Tailscale config: `python3 tailscale/make_serve_config.py <first> <count>`.
For local development without Tailscale use `docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build`.

## Notifications

Set `FACTORY_NOTIFY_URL` (for example `https://ntfy.sh/<a-long-random-topic>`) and `FACTORY_PUBLIC_URL` (the tailnet
address you open the app at) in `.env`. The factory sends one message per new need (a Spec or Ticket set to review, a
stopped ticket, a pull request ready), once only, even across restarts. On an iPad or iPhone, install the ntfy app and
subscribe to the same topic. A message never contains agent output. If the target is down the build carries on, the
failure is recorded on the feature and the message is retried.

## Backups, restore and log retention

- **Backup:** every night (`FACTORY_BACKUP_TIME_UTC`) and after each finished feature, the factory copies a consistent
  snapshot of its database plus the proof files (text proof redacted again) to `FACTORY_BACKUP_TARGET` with rsync over SSH,
  into `snapshots/<timestamp>/` (renamed into place only when complete; the newest 30 are kept). A failed backup is
  recorded, shown on the board and retried after 15 minutes. "Back up now": `POST /api/backups/run`.
  One-time setup: make an SSH key pair, put the public key in the backup machine's `authorized_keys`, set
  `FACTORY_BACKUP_TARGET` and `FACTORY_BACKUP_KEY_FILE` in `.env`.
- **Restore** (stop the stack first; the data folder must be empty or you pass `--force`):

  ```bash
  docker compose run --rm --no-deps backend python -m factory.backup list backup@nas:/srv/backups/factory
  docker compose run --rm --no-deps backend python -m factory.backup restore backup@nas:/srv/backups/factory
  docker compose up -d      # unfinished work resumes from where the backup was taken
  ```

  Add `--snapshot <name>` for an older one. The restore checks the snapshot's checksum and integrity, and re-points the
  recorded file paths if the workspaces folder moved.
- **Retention:** raw log text (agent event streams, gate output, failure details, preview and test logs) is removed after
  `FACTORY_LOG_RETENTION_DAYS` (90). Every record, event, run, cost and screenshot is kept forever; only the raw text is replaced by a note.

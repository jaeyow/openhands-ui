# Final report: the software factory

Everything below is on branches of `jaeyow/openhands-ui`, each ticket as a draft pull request stacked on the one before it. Nothing is merged. The spec and tickets you approved are in `docs/`; proof for each ticket is in `docs/proof/NN`.

## What was built

A FastAPI backend and a Next.js frontend that take one feature at a time from idea to a draft pull request: the Orchestrator (Claude Code) interviews you and writes the Spec and Tickets; you approve them; a worker on the server builds each ticket with a Developer (omp/Qwen4 or Claude Code by rules you can override), then the factory runs the build and tests itself, a separate Reviewer and a separate Verifier (Claude Code) check it, a whole-feature check follows, and the factory pushes one branch and opens one draft PR. You try the finished feature on a Preview, then approve (marks the PR ready) or send it back (becomes new tickets on the same branch). The factory never merges or deploys.

| # | Ticket | PR | Proof highlights |
|---|---|---|---|
| 01 | Walking skeleton | #2 | config, health page, fake-engine test seam |
| 02 | Engine adapter | #3 | all three profiles through the real agent server; pause/interrupt/resume behaviour measured |
| 03 | Data core and chat | #4 | SQLite, append-only events, redaction, Orchestrator chat |
| 04 | Spec interview and approval | #5 | one question at a time; approval gate |
| 05 | Ticket set and approval | #6 | factory validates the proposed tickets in code |
| 06 | Ticket runner | #7 | real run on the sandbox with the browser closed |
| 07 | Test gate and Reviewing | #8 | gate runs in the sandbox, judged by code |
| 08 | Verifying, Preview, Proof | #9 | real headless-browser screenshots |
| 09 | Routing, override, escalation | #10 | reasons recorded; real escalation to Claude Code |
| 10 | Caps, pause, cancel, Needs You | #11 | caps count working time only; real pause/cancel |
| 11 | Ticket tabs | #12 | Activity, Changes, Stats, Logs |
| 12 | Crash and reboot recovery | #13 | 43 crash points; real `kill -9` runs |
| 13 | Whole-feature check and draft PR | #14 | real draft PR, updated in place after a send-back, then approved; also waits out usage limits |
| 14 | Tailnet access and home-screen app | #15 | lock tested; manifest and icons checked |
| 15 | Backup, restore, retention | #16 | real rsync over SSH, restore, 90-day purge |
| 17 | Ticket file importer | #17 | 17 real ticket files imported as cards |
| 16 | End-to-end proofs | (this PR) | 3-ticket feature to a draft PR with the browser closed |

280 backend tests pass; the frontend lints, type-checks and builds.

## "Done means": what is proven and what is not

1. **A multi-ticket run finishes with the browser closed: yes, proven for real** (ticket 06, 12, 16: real agents, real GitHub; the last one built 3 tickets and opened a draft PR in about 6 minutes).
2. **A run recovers correctly after a server reboot: partly.** Not tested with a real reboot, which this sandbox cannot do. Tested for real instead: `kill -9` of the factory at several stages (twice with real agents and a real mid-ticket kill), an agent left paused on the agent server, and a 43-point crash-injection matrix. Not tested: the agent server itself restarting, and Docker's `restart: unless-stopped` actually bringing the stack back.
3. **It starts on both ARM64 and x86: not proven.** It ran natively on ARM64 (aarch64). **No Docker image has been built or run**, and x86 has not been touched: the sandbox cannot run containers and the GitHub Actions jobs for both architectures never left the queue.

## What you need to do or check

- **One pull request:** everything, including the security fixes, is in the integration PR (#19). The 18 stacked PRs are included in it and can be closed after it merges.
- **Security:** read `docs/security-review.md` (no secrets in any history; one serious weakness, agent-planted code running inside the factory through git, was found and fixed; residual risks are listed there).
- **GitHub Actions:** the jobs in `.github/workflows/ci.yml` have been queued for hours with no runner. Check the repository's Actions settings, billing and capacity. Until they run, Docker builds and both architectures are unproven.
- **Merge order:** the PRs are stacked: `#1` (docs), then `#2` ... `#17`, and the ticket 16 PR last (it already includes ticket 17). Merge them in that order, or review each against its base.
- **Before the first real deployment:** a Tailscale auth key and HTTPS enabled for the tailnet; a fine-grained GitHub token limited to your product repo; the backup machine's address and an SSH key; the Qwen4 endpoint address; the agent profiles (default, Claude-code, Oh-My-Pi) in the agent-server config volume.
- **Unverified files:** `agent-server/Dockerfile` (the official image may not contain omp or the Claude Code adapter; I did not invent install commands), the Tailscale container configuration, the compose volumes and ports, and installing the app on an iPad's home screen.

## Things worth knowing

- **Claude's usage limit is real.** A Reviewer hit the 5-hour limit during development and the factory (then) waited for you. It now recognises the limit, shows a quiet notice, and carries on by itself after the reset. Tested with fake limits only.
- **Bugs the real runs found and fixed:** a reply mistaken for the previous reply (the agent server emits bookkeeping events while still saying "finished"); time caps counting time spent waiting for you; a Preview recorded as stopped when it was not; the backend image lacking `git`; dependencies not installed for the whole-feature check; a `send-back` that changed state before checking it could proceed.
- **Pause is soft on omp** (the agent finishes its current step); the UI says "pausing" until it settles. I did not test pause on Claude Code or the default agent live.
- **Qwen4:** omp reports no model name, so the factory records `Qwen4` from config. I took your word that omp uses it.
- **The Planner tab** of vanilla OpenHands could not be fed from this session (no task-tracker tool); progress was reported in messages instead.
- **Costs:** a 3-ticket feature in the sandbox cost about $1.10 of Claude Code (2.1 million tokens); omp/Qwen4 cost nothing per token.
- **Demonstration PRs** I opened on `jaeyow/factory-sandbox` were closed and their branches deleted; the repository's `main` now holds the small Next.js app, and the branch `web-seed` holds the earlier Python demo.

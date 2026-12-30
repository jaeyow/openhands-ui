# Ticket 12 proof

| Criterion | Result |
|---|---|
| Compose restart policy brings services back after reboot | `docker-compose.yml`: `restart: unless-stopped` on every service (agent server, backend, frontend); README says to enable the Docker service at boot. **Not run here:** the build sandbox cannot run Docker; CI (`.github/workflows/ci.yml`) and ticket 16 must prove it. |
| Killing the backend mid-run and restarting loses no work and repeats no push or pull request (fake agents) | `crash-matrix.txt`: 33 crash points, each "before" and "after" the call completes (start of the Orchestrator and of every Developer, Reviewer and Verifier; the Spec-approved message; Preview start and stop; gate and probe commands), plus two cases with crashes in a row and feedback crashes. After every restart the harness checks: the feature is built, exactly 1 Orchestrator + 2 Developers + 2 Reviewers + 2 Verifiers exist, in our records and on the agent server; each one-time event happened once; the chat has one reply per message; git has each commit once; no partial clones; no Preview left running. (Push and PR creation do not exist yet; they arrive in ticket 13 and must follow the same rules.) |
| Side effects are recorded as intent before being performed and are idempotent | Run ids, prompts and workspaces are stored before the engine is called; feedback and chat messages are recorded first and re-sent only if missing from the agent's history; verdicts/rounds/escalations are replay-safe; clones are atomic; see README "Crash and reboot recovery" |
| Real-server check of resuming a run after backend restart | `real-run.txt`: real agents (omp Developer, Claude Code Reviewer and Verifier) and the real factory process; `kill -9` while the Developer of ticket 1 was working, while ticket 1 was in review/verification, and while the Developer of ticket 2 was working. The feature still finished; **7 conversations** exist on the agent server (exactly 1+2+2+2, none duplicated); each one-time event happened once; no preview left; the product's tests pass |
| Output for kill-and-restart scenarios at several points | `real-run.txt` (timeline), `crash-matrix.txt` |

Also in the real run: while the factory was down, ticket 2's agent was interrupted directly on the agent server (what a reboot can leave behind). After the factory came back it noticed the paused agent on an active feature and resumed it (`run.nudged` event, 20 s threshold in this run; default 60 s).

Bugs found and fixed by this ticket's work (each with a regression test):
1. **A reply can be mistaken for the previous one.** In the first real run, after the Spec was approved the factory took the Orchestrator's *old* reply as the answer to the new request: the agent server emits bookkeeping events right after a message while still reporting "finished", and counting events was not a reliable signal. A reply now counts only when the agent itself has acted after the last user message. (`test_bookkeeping_events_after_a_message...`, `test_feedback_noise...`)
2. **A Preview could be recorded as stopped when it had not been.** The record is now changed only after the stop succeeded (found by the crash matrix).

Limits, honestly:
- A true reboot of the machine was not performed (the sandbox cannot be rebooted); a `kill -9` of the factory plus an agent left paused on the real agent server is the closest available, and it is what the matrix and the real run exercise.
- The agent-server Dockerfile and its port are unverified (see the comments in `agent-server/Dockerfile`).
- If the agent server restarts and a conversation it held is lost entirely, a run that already started is *not* silently restarted (that would repeat work); it will show as an error and stop for the Owner's decision.

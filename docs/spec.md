# Software Factory: Spec

Status: **draft, awaiting Owner approval.** Vocabulary follows `GLOSSARY.md`; decisions are in `docs/adr/`.
This spec is stored in `docs/spec.md` and tickets in `docs/tickets/`, not in an issue tracker or `.scratch/`, at the Owner's request.

## Problem Statement

I want to turn a feature idea into a reviewed, verified pull request without sitting at a computer. I work mostly from a 13-inch iPad with no keyboard, over my tailnet. Today I have to drive AI agents by hand, babysit them, and trust that their claims of "done" are true. If my browser closes or the server restarts, work is lost or repeated. I also have no record of which agent did what, what it cost, or why.

## Solution

A web app, the **software factory**, that runs on an always-on Linux server in Docker. I give it a feature idea. An **Orchestrator** agent interviews me, writes a **Spec** and a set of **Tickets**, and I approve them. Factory code then works the Tickets one at a time through To do, In progress, Reviewing, Verifying and Completed, using separate Developer, Reviewer and Verifier agents run by the OpenHands agent server. After the last Ticket, the whole Feature is verified on a **Preview** I can open, and the factory opens one **draft Pull Request**. I approve it from the app, and I merge it myself on GitHub. Everything runs on the server, so closing the browser or turning off the iPad never stops a build. A restart resumes where it left off.

## User Stories

### Starting and talking
1. As the Owner, I want to open the factory over my tailnet on my iPad, so that I can work without a computer.
2. As the Owner, I want the app to be installable to the iPad home screen over HTTPS, so that it feels like an app.
3. As the Owner, I want to describe a feature idea in the Orchestrator chat, so that a Feature is created.
4. As the Owner, I want the Orchestrator to ask me requirements questions one at a time, so that I can answer on a touch screen.
5. As the Owner, I want the Orchestrator chat to stay at the bottom of every screen, so that I can talk to it from anywhere.
6. As the Owner, I want every message I send, even from a Ticket screen, to go to the Orchestrator, so that there is one place agents hear from me.
7. As the Owner, I want to see which Feature or Ticket a chat message was sent from, so that the Orchestrator has context.
8. As the Owner, I want large touch targets and no need for keyboard shortcuts, so that the iPad is comfortable.
9. As the Owner, I want to dictate answers, so that I avoid typing on glass (relies on iPad dictation, no app feature needed).

### Spec and tickets
10. As the Owner, I want to read the Spec on its own screen, so that I can judge it before work starts.
11. As the Owner, I want to approve the Spec or send it back with a reason, so that the Orchestrator revises it.
12. As the Owner, I want the Orchestrator to break the approved Spec into small, sequential Tickets, so that each is easy to build and check.
13. As the Owner, I want to see all Tickets with their order and blockers before building begins, so that I can approve the plan.
14. As the Owner, I want to approve or reject the Ticket set, with a reason, so that nothing is built that I didn't agree to.
15. As the Owner, I want nothing to be built until the Spec and Ticket set are approved, so that no tokens are wasted.

### Building
16. As the Owner, I want Tickets worked strictly one at a time in order, so that the result is predictable.
17. As the Owner, I want each Ticket to get a fresh clone of the Product, so that Tickets cannot interfere with each other.
18. As the Owner, I want the Developer, Reviewer and Verifier to be separate agents, so that no agent marks its own work.
19. As the Owner, I want factory code to run the Product's build and test commands and require them to pass, so that "done" is proven, not claimed.
20. As the Owner, I want a failed Gate to send the Ticket back to the Developer with the details, so that problems get fixed.
21. As the Owner, I want the Reviewer to read the diff against the Ticket's acceptance criteria, so that scope creep and defects are caught.
22. As the Owner, I want the Verifier to run the Product and use it in a headless browser, so that behaviour is checked for real.
23. As the Owner, I want screenshots, test output and logs saved as Proof per Ticket, so that I can see evidence.
24. As the Owner, I want a final whole-Feature verification after the last Ticket, so that the pieces are shown to work together.
25. As the Owner, I want a Preview of the Feature on the server over my tailnet, so that I can try it myself.
26. As the Owner, I want agents to have no GitHub credentials, so that a misbehaving agent cannot push or delete anything.
27. As the Owner, I want agents confined to a locked-down container that cannot see the factory database or secrets, so that a runaway agent does little harm.

### Routing
28. As the Owner, I want each Ticket automatically routed to omp with Qwen4 or to Claude Code by clear rules, so that cheap work is cheap and hard work gets the stronger agent.
29. As the Owner, I want writing, docs, small fixes and clear well-tested tasks to go to Qwen4, so that cost stays low.
30. As the Owner, I want architecture, planning, hard bugs, unclear or risky changes (login, data, security), review and final verification to go to Claude Code, so that quality is high where it matters.
31. As the Owner, I want unsure cases to go to Claude Code for code and Qwen4 for writing, so that there is a default.
32. As the Owner, I want to override the Route for any Ticket manually, so that I stay in control.
33. As the Owner, I want the reason each agent was chosen to be recorded and shown, so that I can audit routing.
34. As the Owner, I want a Ticket escalated to Claude Code with its full history after two failed test or review rounds, so that stuck work gets help.

### Caps and control
35. As the Owner, I want Caps on retries, time, tokens and money per Ticket and Feature, so that nothing runs away.
36. As the Owner, I want work to stop and ask me when a Cap is hit, with options to raise it, change the Route, or abandon, so that I decide.
37. As the Owner, I want to pause a Feature or Ticket, so that I can hold work.
38. As the Owner, I want the UI to say "pausing" until the agent actually stops, so that I am not misled (pause is soft on some agents).
39. As the Owner, I want to cancel a running Ticket and have the agent stop immediately, so that I can stop a bad run.
40. As the Owner, I want to resume a paused or interrupted Ticket from where it stopped, so that work isn't repeated.
41. As the Owner, I want to abandon a Feature while keeping its history and branch, so that nothing is lost.

### Board and visibility
42. As the Owner, I want a Kanban board with To do, In progress, Reviewing, Verifying and Completed, so that I see everything at a glance.
43. As the Owner, I want a clear "Needs You" indicator, visible on every screen, whenever anything waits on me, so that I never miss a question.
44. As the Owner, I want each Feature to show a Feature Status of active, waiting on me, paused, abandoned or completed, so that I know its state.
45. As the Owner, I want to open a Ticket and see tabs Ticket, Activity, Changes, Proof, Stats and Logs, so that I can drill down.
46. As the Owner, I want Activity to show the agent's steps in time order, so that I can follow what happened.
47. As the Owner, I want Changes to show the diff for the Ticket, so that I can review code on the iPad.
48. As the Owner, I want Stats to show agent, model, time, tokens and cost per Agent Run, so that I see what each Ticket used.
49. As the Owner, I want Logs to show raw output with secrets redacted, so that I can debug safely.
50. As the Owner, I want the board to update live without refreshing, so that I can watch progress.

### Pull request
51. As the Owner, I want the factory to push one branch for the Feature and open one draft Pull Request, so that I get a normal GitHub review flow.
52. As the Owner, I want a PR screen with the Spec, Tickets, Proof, diff summary and Preview link, so that I can decide in one place.
53. As the Owner, I want to approve, which marks the pull request ready, or send it back with a reason, so that I control what ships.
54. As the Owner, I want sent-back reasons to become new Tickets on the same Feature that update the same branch, so that changes follow the same gates.
55. As the Owner, I want the factory never to merge or deploy, so that those stay my decision.

### Reliability and data
56. As the Owner, I want builds to continue when my browser is closed or iPad is off, so that I can walk away.
57. As the Owner, I want the system to restart automatically after a crash or reboot and resume without losing or repeating work, so that I can trust it.
58. As the Owner, I want all Features, Tickets, Agent Runs and Events stored in SQLite and kept forever, so that I have a full history.
59. As the Owner, I want every stage change, question, my answer and my reasons recorded as Events, so that decisions can be traced.
60. As the Owner, I want raw logs deleted after 90 days while records stay, so that disk use is bounded.
61. As the Owner, I want secrets redacted from logs and stored text, so that tokens never leak.
62. As the Owner, I want an automatic backup to another machine on my tailnet over SSH, so that I can recover from disk loss.
63. As the Owner, I want to restore from a backup with a documented command, so that the backup is usable.
64. As the Owner, I want server addresses, model endpoints, repo and commands set in config, so that I can move to any Linux server, ARM64 or x86.
65. As the Owner, I want the app not to depend on the DGX Spark, so that I can run it elsewhere later.
66. As the Owner, I want the agent engine to be replaceable, so that I'm not locked to OpenHands.

## Implementation Decisions

### Shape
- Docker Compose on one Linux host, ARM64 and x86 images. Services: the **factory** (FastAPI backend plus Next.js frontend, one container or two), the **agent server** (OpenHands, separate locked-down container, ADR 0004), and a **Tailscale** container that serves HTTPS on the tailnet (ADR 0005). Config is environment/file based: product repo and branch, build/test/run commands, agent server URL, model endpoints, caps, backup target, tailnet name.
- The app refuses connections not arriving through the tailnet container and listens on no public interface.
- Everything long-running lives in a **worker** inside the backend process or a sibling process, never tied to a browser connection. The frontend only reads state and sends commands.

### Workflow engine (ADR 0001)
- A durable state machine in our code. Feature steps: Interview → Spec (Owner approval) → Tickets (Owner approval) → Build → Whole-Feature Verification → Draft Pull Request (Owner approval) → Done. Ticket stages: To do, In progress, Reviewing, Verifying, Completed.
- Each stage transition is an atomic database write that also appends an Event. Every external side effect (start agent run, push branch, open pull request) is recorded as intent first, then performed idempotently, then marked done, so a crash never repeats or loses work.
- On startup the worker reconciles: any Agent Run marked running is looked up on the agent server by its stored conversation id; finished runs are collected, running ones re-attached, missing ones restarted from the last durable step.
- The Orchestrator proposes actions as structured output (for example "create tickets", "change route", "ask Owner"). Factory code validates each against the current state and applies or rejects it.
- Tickets run strictly sequentially in dependency order. One Feature at a time.

### Agent Engine adapter (ADR 0002)
- One module defines an engine-neutral interface: start run, get status, get final response, list events, get usage, pause, interrupt, resume, send message. The OpenHands implementation speaks REST to the agent server.
- Verified against agent server 1.73.1: a run is started by creating a conversation with a profile and an initial message; status comes from the conversation's execution status (idle, running, paused, finished, error); the final answer comes from the final-response endpoint; history comes from the paginated event search; token and cost usage come from the conversation's stats; follow-up messages use the events endpoint; pause is soft and interrupt is immediate; resume is a run call and can briefly conflict while an old run winds down.
- Token accounting for Claude Code must sum cache read and write counts, because plain prompt tokens are tiny.
- Claude Code authentication: the agent server holds the token but does not pass it to Claude Code automatically; the factory reads it and passes it per conversation. Treat this as configuration.
- omp reports no model name; the factory records the model it intended, from config.

### Routing
- A rules module takes Ticket attributes (kind: code or writing, risk flags such as login/data/security, clarity, test coverage) and returns a Profile plus a stored reason. Rules follow the Owner's routing policy. Owner override wins and is recorded.
- Escalation after two failed test or review rounds hands Claude Code the full Ticket history.
- Review and final verification always use Claude Code. The Orchestrator uses Claude Code (switchable in config).

### Caps
- Defaults: 2 failed rounds on the routed agent then escalate; 2 more on Claude Code then stop and ask. 45 minutes per Ticket, 20 minutes per Agent Run. 2 million tokens per Ticket on Qwen4. Claude Code spend $5 per Ticket and $25 per Feature. All configurable. A hit Cap sets the Feature to waiting on me with options.

### Data (SQLite)
- Tables: features, tickets, agent runs (agent, model, started, ended, tokens by kind, cost, conversation id, route reason), events (append-only: stage changes, questions, answers, reasons, caps), approvals, proofs, and a settings snapshot. Feature Status values: active, waiting on me, paused, abandoned, completed.
- Records are kept forever. A nightly job deletes raw log bodies older than 90 days and keeps their metadata.
- A redaction layer removes known secrets and token-shaped strings before anything is stored or shown.
- Backup: a scheduled job copies a consistent snapshot of the database and proof files to an SSH/rsync target from config, after each completed Feature and nightly. A documented restore command exists.

### Git and sandboxes (ADR 0003)
- The factory creates a fresh clone per Ticket in the shared workspaces folder. The Developer commits locally. Factory code pushes the Feature branch and opens the draft Pull Request using a fine-grained token limited to the product repository. Agents never receive this token.
- The factory itself never merges, never deploys.

### Preview and verification (ADR 0006)
- The factory runs the Product's run command for the Feature branch on a server port reachable over the tailnet and exposes its link in the app. The Verifier uses a headless browser against it. Per-ticket checks and one whole-Feature check store Proof.

### UI
- Next.js, touch-first, usable at iPad sizes in portrait and landscape. Screens: Board with Orchestrator chat docked at the bottom; Feature list; Spec approval; Ticket set approval; Ticket drill-down (Ticket, Activity, Changes, Proof, Stats, Logs); Pull Request approval with Preview link; Settings (read-only view of config in v1). A persistent Needs You indicator in the header. Live updates by server-sent events or polling.
- Installable as a web app on the iPad home screen.

### Pipeline for the first run
- The factory is built by plain OpenHands in this repository. `jaeyow/factory-sandbox` is a throwaway Product used for end-to-end proof.

## Testing Decisions

- A good test checks external behaviour through the **factory's HTTP API** only (the single seam), never internal functions. It starts Features and Tickets, sends chat messages, approves screens, then asserts on responses, the database's recorded Events and the board state.
- The agent server is replaced at the engine-adapter boundary by a **scripted fake** that returns canned statuses, events, usage and failures on command. This lets tests cover routing, gates, caps, escalation, pause/cancel, and cost accounting quickly and free.
- Crash recovery is tested by killing the backend process mid-run and restarting it against the same database and the fake, asserting no repeated or lost side effects.
- A small number of **end-to-end checks** run against the real agent server and `factory-sandbox`, covering the three Done criteria: a multi-ticket run with the browser closed; recovery after a server reboot; and start on both ARM64 and x86.
- UI is verified by screenshots on an iPad-sized viewport, kept as Proof for each UI ticket. No component unit tests.
- Backup is tested by backing up to a local SSH target and restoring into an empty database.
- Prior art: none in this repository (it is empty); the sandbox repository starts empty too.

## Out of Scope

- Multiple Products, parallel Tickets and worktrees, an all-Features overview with progress bars, date presets and calendar filters, search, archive, linked follow-ups for merged Features. (Owner notifications are in: see ticket 22. The factory posts one message per new need to an ntfy-style URL.)
- Auto-merge or any deployment.
- App login or multi-user support.
- A container per Ticket.
- The Vercel preview as the primary preview.
- Editing config in the UI.

## Further Notes

- **Pause is soft on omp**: the agent finished its current step after pause. The UI shows "pausing" until the status settles. Claude Code pause is not yet checked.
- **Open item for build time**: confirm which model omp is actually using (assumed Qwen4); confirm the Qwen4 endpoint address in config.
- **Backup target** host, user and path to be supplied before first deployment.
- **Tailscale** needs an auth key and HTTPS enabled for the tailnet.
- **GitHub token**: the Owner will supply a fine-grained token limited to the product repository. The factory's own repo is `jaeyow/openhands-ui`; its builds use plain OpenHands and the Owner's review.
- **Planner tab**: not available to this session. Progress is tracked in replies and `docs/tickets/`.
- This spec lives in `docs/` and tickets in `docs/tickets/`, instead of the issue tracker the Pocock skills default to.

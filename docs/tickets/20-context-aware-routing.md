# 20: Route by prompt size, not only by labels

**What to build:** Routing uses the Orchestrator's risk, kind, size and clarity labels only. Add the real size of the Developer prompt (ticket body, acceptance criteria and the full approved spec) and a configurable context budget for the small model. A ticket whose prompt is over budget goes to the stronger agent, with the reason recorded. A run restarted after running out of context gets a shorter prompt (the ticket and a pointer to the spec file, not the whole spec). A ticket that overflowed twice on the small model moves to the stronger agent.

**Blocked by:** 06 (Ticket runner)

**Status:** ready-for-agent

- [ ] A setting holds the small model's prompt budget; an over-budget ticket is routed to Claude Code with that reason shown
- [ ] The Owner's override still wins
- [ ] A restarted Developer prompt is shorter than the first one
- [ ] Two context restarts on the small model escalate the ticket, and the reason is recorded
- [ ] Tests cover each rule through the HTTP API with the fake engine

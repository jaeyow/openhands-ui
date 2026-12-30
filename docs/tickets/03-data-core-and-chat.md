# 03: Data core and chat

**What to build:** The SQLite schema for features, tickets, agent runs, events and approvals exists, with secret redaction. The Owner can open the app, type to the Orchestrator (Claude Code) in the chat dock at the bottom, and get a reply. A Feature appears on an empty board and every message is recorded as an Event.

**Blocked by:** 02

**Status:** ready-for-agent

- [ ] Schema is created by migration and survives restart
- [ ] Redaction removes known secrets and token-shaped strings before storage and display (tests with sample tokens)
- [ ] Chat messages round-trip through the Orchestrator run and are stored with the Feature
- [ ] Events are append-only; the board shows the Feature with its Feature Status
- [ ] Screenshot of the board and chat on an iPad-sized viewport

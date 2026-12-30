# 09: Routing, override and escalation

**What to build:** Each Ticket is routed automatically to omp with Qwen4 or to Claude Code by the Owner's rules, with the reason stored and shown. The Owner can override the Route per Ticket. After two failed test or review rounds the Ticket escalates to Claude Code with its history.

**Blocked by:** 07

**Status:** ready-for-agent

- [ ] Rules table-tested: writing/docs/small/clear to Qwen4; architecture, planning, hard bugs, risky (login, data, security), review, verification to Claude Code; unsure defaults by code vs writing
- [ ] Reason recorded and visible on the Ticket
- [ ] Manual override wins and is recorded
- [ ] Escalation passes the full history to Claude Code
- [ ] Test shows escalation after exactly two failed rounds

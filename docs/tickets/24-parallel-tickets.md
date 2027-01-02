# 24: Run independent tickets in parallel

**What to build:** Tickets are worked strictly one at a time (spec story 16). With blockers honoured (ticket 19), run tickets that do not depend on each other at the same time, each in its own clone, up to a configurable limit. Integrating becomes a real merge instead of fast-forward only, and a conflict stops that ticket with a clear message. This reverses a decision in `docs/spec.md`; update it.

**Blocked by:** 19 (Blockers decide which ticket runs next)

**Status:** ready-for-agent

- [ ] Up to N unblocked tickets run at once; the default stays 1
- [ ] Integration handles non-conflicting parallel work, and reports a conflict to the Owner
- [ ] Caps, pause, cancel and crash recovery still work with several tickets running
- [ ] Tests cover two parallel tickets, a conflict, and a restart mid-run

# 06: Ticket runner

**What to build:** Approved Tickets run one at a time in order. Each gets a fresh clone of the Product and a Developer agent. The board moves a Ticket from To do to In progress and updates live. Work continues with the browser closed.

**Blocked by:** 05

**Status:** ready-for-agent

- [ ] Only one Ticket is in progress at a time, in dependency order
- [ ] Each Ticket works in its own fresh clone inside the agent container, with no GitHub credentials
- [ ] Board updates live without refresh
- [ ] A test starts a run, drops the client, and the run still completes
- [ ] Proof of a real run on the sandbox repository

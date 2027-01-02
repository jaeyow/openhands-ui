# 29: One limit of 4 running tickets for the whole factory, shared fairly between Products

**What to build:** `max_parallel_tickets` applies inside one Runner pass. Make it a factory-wide limit (default 4, editable in the app). Tickets with no unfinished blockers run together, within a Feature and across Features and Products. When slots are scarce, hand them out round-robin between Products that have ready tickets; a Product alone may use all slots. A merge conflict still stops only the later ticket.

**Blocked by:** 25, 26

**Status:** ready-for-agent

- [ ] At most N tickets run at once in total; default 4; N editable in the app and stored in the database
- [ ] Two Products with ready tickets each get their share; one alone uses all slots
- [ ] Caps, pause, cancel and crash recovery hold with tickets from several Products running
- [ ] Preview ports and workspaces are never shared between Products
- [ ] Tests: 6 ready tickets on A and 2 on B with a limit of 4 start 2 and 2; restart mid-run resumes all

# 19: Blockers decide which ticket runs next

**What to build:** The runner currently takes the first unfinished ticket by creation order and ignores each ticket's `blocked_by`. Make the runner pick the first unfinished ticket whose blockers are all completed, and stop with a clear message if no ticket can run (for example a blocked cycle). A blocker the Owner deleted no longer blocks, because it was removed on purpose; a cancelled blocker still blocks until it is retried. The Owner can fix a stopped feature by changing a ticket's blockers or deleting a ticket, and the feature carries on.

**Blocked by:** 18 (Edit, delete and reorder To do tickets)

**Status:** ready-for-agent

- [ ] A ticket is not started until every ticket it is blocked by is completed
- [ ] If nothing can run, the feature stops and tells the Owner which ticket is waiting on which
- [ ] Existing features without blockers behave exactly as before
- [ ] Tests cover an out-of-order blocker, a deleted blocker, a cycle and fixing a cycle by editing the blockers

# Progress

Branch `factory-improvements`. Updated with every commit; `git log --oneline` has the detail.
Tickets are in `docs/tickets/`.

| Item | What it does | Status | Notes |
|---|---|---|---|
| Context overflow | An agent that runs out of context continues in a fresh run | Done | Developer, Reviewer and Verifier. Up to `max_context_restarts` per ticket and role |
| Add a ticket mid-build | The Owner adds a ticket while a feature is being built | Done | Refused once the whole-feature check has started |
| 18 | Edit, delete and reorder To do tickets | Done | Board screenshot still to take |
| 19 | Blockers decide which ticket runs next | Done | 326 tests passed |
| 20 | Route by prompt size, not only by labels | Done | Small-model prompt budget 12000 tokens (setting). Two overflows escalate to Claude Code |
| 21 | Create the product repository | Done | Needs a GitHub token allowed to create repositories. The Owner's choice is saved in the database (migration 18) |
| 22 | Notify the Owner when something needs them | Done | Set `FACTORY_NOTIFY_URL` and `FACTORY_PUBLIC_URL` (see README) |
| 23 | Bring GitHub CI results and PR comments back | Done | Token needs Checks, Pull requests and Issues read |
| 24 | Run independent tickets in parallel | Done | `max_parallel_tickets`, default 1. A merge conflict stops only the later ticket |

## Known limits
- Context overflow is detected only when the run ends in an error or stuck state. A run that ends quietly after a context message is not caught.
- Not yet pushed or opened as a pull request.

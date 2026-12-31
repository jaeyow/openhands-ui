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
| 21 | Create the product repository | In progress (agent) | Token needs permission to create repos |
| 22 | Notify the Owner when something needs them | In progress (agent) | Changes the spec's "no phone notifications" |
| 23 | Bring GitHub CI results and PR comments back | In progress (agent) | |
| 24 | Run independent tickets in parallel | Not started | Changes the spec's "one at a time" rule |

## Known limits
- Context overflow is detected only when the run ends in an error or stuck state. A run that ends quietly after a context message is not caught.
- Not yet pushed or opened as a pull request.

# Progress

Branch `factory-improvements`. Updated with every commit; `git log --oneline` has the detail.
Tickets are in `docs/tickets/`.

| Item | What it does | Status | Notes |
|---|---|---|---|
| Context overflow | An agent that runs out of context continues in a fresh run | Done | Developer, Reviewer and Verifier. Up to `max_context_restarts` per ticket and role |
| Add a ticket mid-build | The Owner adds a ticket while a feature is being built | Done | Refused once the whole-feature check has started |
| 18 | Edit, delete and reorder To do tickets | Done | Board screenshot still to take |
| 19 | Blockers decide which ticket runs next | Done | Full suite result pending at commit time |
| 20 | Route by prompt size, not only by labels | Not started | |
| 21 | Create the product repository | Not started | Token needs permission to create repos |
| 22 | Notify the Owner when something needs them | Not started | Changes the spec's "no phone notifications" |
| 23 | Bring GitHub CI results and PR comments back | Not started | |
| 24 | Run independent tickets in parallel | Not started | Changes the spec's "one at a time" rule |

## Known limits
- Context overflow is detected only when the run ends in an error or stuck state. A run that ends quietly after a context message is not caught.
- Not yet pushed or opened as a pull request.

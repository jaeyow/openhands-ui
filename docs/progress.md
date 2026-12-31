# Progress

Branch `factory-improvements`. Updated with every commit; `git log --oneline` has the detail.
Tickets are in `docs/tickets/`. Ticked means built, tested and committed.

## Done outside the numbered tickets
- [x] An agent that runs out of context continues in a fresh run (Developer, Reviewer, Verifier), up to `max_context_restarts` per ticket and role
- [x] The Owner can add a ticket while a feature is being built (not once the whole-feature check has started)

## Numbered tickets
- [x] 18 Edit, delete and reorder To do tickets (board screenshot still to take)
- [ ] 19 Blockers decide which ticket runs next
- [ ] 20 Route by prompt size, not only by labels
- [ ] 21 Create the product repository
- [ ] 22 Notify the Owner when something needs them
- [ ] 23 Bring GitHub CI results and PR comments back
- [ ] 24 Run independent tickets in parallel

## Known limits
- Context overflow is detected only when the run ends in an error or stuck state. A run that ends quietly after a context message is not caught.
- Not yet pushed or opened as a pull request.

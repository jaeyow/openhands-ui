# 13: Whole-feature check and draft pull request

**What to build:** After the last Ticket, the Verifier checks the whole Feature against the Spec on the Preview. Then the factory pushes one branch and opens one draft Pull Request using its own limited token. The PR screen shows Spec, Tickets, Proof, diff summary and Preview link. Approve marks the pull request ready. Send back with a reason creates new Tickets on the same Feature that update the same branch.

**Blocked by:** 08, 10

**Status:** ready-for-agent

- [ ] Whole-Feature verification must pass before any push
- [ ] Branch push and draft PR creation are idempotent and use only the factory's token
- [ ] Approve marks the PR ready; the factory never merges
- [ ] Send back creates new Tickets that run through all gates and update the same branch
- [ ] Proof of a draft PR on the sandbox repository and screenshots of the PR screen

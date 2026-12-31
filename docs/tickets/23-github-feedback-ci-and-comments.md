# 23: Bring GitHub CI results and PR comments back

**What to build:** After the draft pull request opens, the factory never hears from GitHub again. Read the pull request's CI status and review comments. Show them on the pull request screen, and let the Owner send a failing check or a comment back as a new ticket (using the add-ticket flow).

**Blocked by:** 13 (Whole-feature check and draft PR), 18 (Edit, delete and reorder To do tickets)

**Status:** ready-for-agent

- [ ] The pull request screen shows CI status per check and the review comments
- [ ] One action turns a failing check or a comment into a ticket on the same feature
- [ ] The factory still never merges
- [ ] Tests use the fake GitHub

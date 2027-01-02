# 23: Bring GitHub CI results and PR comments back

**What to build:** After the draft pull request opens, the factory never hears from GitHub again. Read the pull request's CI status and review comments. Show them on the pull request screen, and let the Owner send a failing check or a comment back as a new ticket (using the add-ticket flow).

**Blocked by:** 13 (Whole-feature check and draft PR), 18 (Edit, delete and reorder To do tickets)

**Status:** ready-for-agent

- [ ] The pull request screen shows CI status per check and the review comments
- [ ] One action turns a failing check or a comment into a ticket on the same feature
- [ ] The factory still never merges
- [ ] Tests use the fake GitHub

## How it was built

- `GET /api/features/{id}/pr/feedback` reads check runs (for the feature repo's `HEAD`, the pushed commit) and reviews, inline comments and issue comments live from GitHub. If GitHub is not configured or a call fails, the response is still 200 with an `error` text and whatever did load; the PR screen shows it.
- `POST /api/features/{id}/pr/feedback-ticket {"item": "check-<id>" | "<review|inline|issue>-<id>"}` re-reads GitHub (the browser never supplies the text), builds a ticket and calls `Runner.add_feedback_ticket`: the ticket takes the next number, the feature goes from `pr_review` back to `building`, the review Preview stops. Nothing in `_step` changed: the new ticket is last, so it runs, and because the last ticket is then not a whole-feature check, `_start_feature_check` adds a fresh check after it; `_publish` then updates the same branch and the same pull request.
- Ticket text: check name + the last 2000 characters of title/summary, or the first 2000 characters of the comment; redacted, quote markers neutralised, wrapped between `<<<BEGIN/END QUOTED GITHUB TEXT>>>` with a warning that it is data, not instructions.
- Needs a token that can read checks (fine-grained: Checks read, Pull requests read, Issues read; classic: `repo`).
- No migration.

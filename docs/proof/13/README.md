# Ticket 13 proof

| Criterion | Result |
|---|---|
| Whole-feature verification must pass before any push | `test_nothing_is_pushed_or_opened_until_the_whole_feature_check_passes`: a failed check leaves the remote empty and makes no GitHub call; the Owner is offered "Plan fix tickets", "Run the check again", or abandon |
| Push and draft PR creation are idempotent and use only the factory's token | `crash-matrix`: a crash before/after `git push`, before/after opening the PR, and while looking for an existing PR each end with exactly one PR and one pushed branch; the token is added only to a github.com https URL, never stored in a clone, scrubbed from errors; pushes are never forced (`test_a_push_that_would_overwrite...` is refused) |
| Approve marks the PR ready; the factory never merges | Real GitHub: `result.txt` shows the PR draft after publish and, after approval, `isDraft:false, state:OPEN, mergedAt:null`. `test_there_is_no_way_to_merge_anywhere_in_the_code` fails if a merge call is ever added |
| Send back creates new tickets that run through all gates and update the same branch | Real run: the reason became a new ticket (numbering continued), ran Developer, Reviewer, Verifier, then a second whole-feature check; GitHub shows the **same PR #1** going from 2 to 3 commits (not a second PR); tests check the branch and the single `create_draft` call |
| Proof of a draft PR on the sandbox repository and screenshots of the PR screen | `result.txt`, `02-pr-screen-draft.png`, `03-pr-send-back.png`, `04-extra-tickets.png`, `05-pr-screen-updated.png`, `06-pr-approved.png` |

Design: the whole-feature check is a final *system ticket* (numbered -1, -2, ...; it never takes a number the Owner's tickets would use), so it reuses
the Preview, Verifier, Proof, caps, retries and crash recovery. While you review, a Preview of the finished feature is kept running (a button restarts it if lost).
After approval the Preview is stopped. The demo PR was closed and its branch deleted afterwards.

Also in this ticket (found by the real run, when Claude's 5-hour usage limit stopped a Reviewer and the factory sat waiting for the Owner):
- **Usage limits are waited out, not treated as failures.** The factory reads the reset time ("resets 2:50pm (UTC)", +1 minute; 30 minutes if unreadable), marks the run `rate_limited`, shows a quiet "waiting" banner, does not set Needs You, and carries on with a fresh run after the reset (a new Developer is told to pick up from `git log`; Reviewer/Verifier simply start again; the Orchestrator is asked again). Tests: `test_usage_limit.py` (13). Not exercised live: only a fake limit (the real one happened before the code existed).
- The CI workflow is now installed at `.github/workflows/ci.yml` (the login now has the `workflow` scope).

Limits: the Preview link uses `localhost` here; on the real server set `FACTORY_PREVIEW_PUBLIC_URL_TEMPLATE` to the tailnet address. Merging is left to you on GitHub, by design.

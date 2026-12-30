# Ticket 10 proof

| Criterion | Result |
|---|---|
| Each Cap triggers a stop with options (raise, change Route, abandon) and sets the Feature to waiting on me | Tests for every Cap: run time, ticket time, Qwen tokens (Claude tokens are not counted), money per ticket, money per feature (`pytest.txt`, `test_control.py`). Real run: `04-cap-hit-needs-you.png`, `result.txt` (14 cap hits and raises with a deliberately tiny 15-second run cap). Options: raise, retry from a fresh clone, abandon; change the agent on the ticket page, then retry. |
| Pause shows "pausing" until settled; Cancel uses interrupt; Resume continues from where it stopped | Real run: `02-pausing.png` ("Pausing... the agent is finishing its step") then `03-paused.png`, Resume; `06-cancelled-needs-you.png`. Tests: soft pause stays "pausing" while the agent keeps working; a finished-while-paused result is collected on resume; cancel sends an interrupt and shuts down a Preview |
| Abandon keeps history and branch | `test_abandon_keeps_the_history_and_the_branch_and_nothing_runs_again` |
| Needs You appears on every screen and clears when resolved | Header badge with the reason (`04`, `06`); the attention panel on the board; tests check it appears for caps, stops and cancels and clears after raise, retry, abandon |
| Tests cover each Cap using the fake engine | `test_control.py` (21 tests) |

A bug found and fixed during this ticket's real run: time caps first measured wall-clock time, so time spent waiting for the Owner (or paused) used up the cap
(a run showed "16.16 of 15.5 minutes" after the script waited at a prompt). Caps now count only active working time, and resume, raise and retry restart the clock.
Tests: `waiting_for_the_owner_never_uses_up_a_time_cap` (three hours paused, no cap hit), `the_worker_counts_only_active_time_between_passes`.

Limits: pause was exercised for real on omp only (Claude Code pause is not yet observed on a live run); the real run used a 15-second run cap and a 10-second pause settle time
to make the prompts appear quickly (defaults are 20 minutes and 10 seconds). Raising a Cap adds one more base allowance each time.

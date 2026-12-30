# Ticket 06 proof

| Criterion | Result |
|---|---|
| One Ticket in progress at a time, in dependency order | Test `tickets_run_one_at_a_time_in_order...` checks the stage list at each step; `run-log.txt` shows `1:in_progress 2:todo 3:todo` then `1:completed 2:in_progress ...` |
| Fresh clone per ticket, no GitHub credentials | Tests (clone holds no token; token only added to github https URLs and scrubbed from errors); `result.txt` (no credentials in any clone) |
| Board updates live without refresh | `02-ticket-1-in-progress.png` (card moved to In progress by the worker, the page polls) |
| Run continues with the browser closed | `run-log.txt`: "BROWSER CLOSED" at 12:13:09; the build finished with only the server running; test `the_build_needs_no_client...` |
| Proof of a real run on the sandbox repository | `result.txt`: three commits by real omp/Qwen4 Developers on the private `jaeyow/factory-sandbox`, tests written by them pass, `python hello.py` prints "Hello, factory!"; `03-after-reopening-all-completed.png` |

Interim behaviour, by design: the Developer is fixed to omp from config (routing is ticket 09) and a ticket becomes Completed as soon as
its work is committed and integrated; the test gate, review and verification (tickets 07 and 08) slot into the stage pipeline later.
Developer runs use a client-chosen run id stored first, so a crash cannot start a duplicate (recovery is ticket 12).
Nothing is pushed to GitHub yet (ticket 13).

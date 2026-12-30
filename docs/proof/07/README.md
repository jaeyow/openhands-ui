# Ticket 07 proof

| Criterion | Result |
|---|---|
| Failing tests block the move to Reviewing | `pytest.txt`: `test_failing_tests_block_reviewing_and_the_developer_gets_the_output` (gate output shown in the stored events and sent to the Developer) |
| Reviewer feedback returns the Ticket to the Developer with the details | `test_requested_changes_go_back_to_the_developer_and_then_to_a_fresh_review` |
| Each failed round recorded as an Event and counted | `ticket.round_failed` events with the round number; `test_two_failed_rounds_stop_the_ticket_and_ask_the_owner` |
| Developer, Reviewer and Verifier are always separate runs | Tests check the Reviewer is a different run, a different profile (Claude Code) and a fresh run each round; `result.txt` lists the separate agent runs. The Verifier arrives in ticket 08. |
| Test output shown for pass and fail | Fail: tests above (fake agent, real git). Pass: a real run on the private sandbox repo: `result.txt`, `run-log.txt`, screenshots `02`-`04` (Reviewing column at `03-reviewing.png`) |

What was real and what was not: the pass path ran for real (omp/Qwen4 Developer, the build and test commands executed in the sandbox
through the agent server and judged by factory code, a real Claude Code Reviewer approved both tickets with reasons). The failure and
change-request paths were exercised with a scripted agent because real agents do not fail on demand.

Security notes: the gate runs product commands in the agent sandbox, never on the factory host (ADR 0004). A Reviewer that modifies or commits
code is reverted and the incident recorded (tested).
Interim: after two failed rounds the ticket stops and asks the Owner; automatic escalation to Claude Code arrives in ticket 09 and the full Caps in ticket 10.

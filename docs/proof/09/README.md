# Ticket 09 proof

| Criterion | Result |
|---|---|
| Rules: writing, docs, small and clear code to Qwen4; architecture, planning, hard, risky (login, data, security), review and verification to Claude Code; unsure defaults by code vs writing | `pytest.txt`: `test_routing_rules` table (10 cases incl. risk beating everything, unsure writing to Qwen4, unsure code to Claude Code); review and verification always use Claude Code (`result.txt`) |
| Reason recorded and visible on the Ticket | `result.txt` (ticket, agent run and event records); ticket page `03-override-ticket-2.png`, `04-ticket-1-escalated.png` |
| Manual override wins and is recorded | Real run: Owner overrode ticket 2 (rules would pick Claude Code: it touches data) to omp from the UI, with a reason; it ran on omp with reason "Owner override: ..." (`result.txt`); tests cover override before start, on retry, clearing, validation |
| Escalation passes the full history to Claude Code | Test `two_failed_rounds_on_omp_escalate...` checks the same workspace, earlier commits, and the failure output in Claude's prompt; real run: ticket 1 escalated omp to Claude Code (`result.txt`, `04-ticket-1-escalated.png`) |
| Escalation after exactly two failed rounds | Tests: round 1 stays on omp, round 2 escalates (default caps 2 and 2); Claude gets its own 2 rounds then the Owner is asked; escalates once, never loops; a ticket that starts on Claude is not escalated |

How the real escalation was produced, honestly: real agents do not fail on demand, so for the live run the test command was a deliberate one-time failure
of the factory's own check on ticket 1 (the runner now sets `FACTORY_GATE=1` for its official gate runs so a product can tell them from a developer's own run), and the cap was
set to 1 failed round. The escalation machinery, the hand-over to a real Claude Code agent, the review and the verification that followed were all real.
Default caps remain 2 and 2 (tests).

Notes: the Orchestrator now supplies Size and Clarity for each ticket (optional; the cautious defaults are medium and unclear, which routes code to Claude Code).
The product's own `.gitignore` is missing in the throwaway repo, so agents committed compiled bytecode; that is a product matter, not a factory one.

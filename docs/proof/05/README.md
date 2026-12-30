# Ticket 05 proof

| Criterion | Result |
|---|---|
| Ticket set screen lists title, order, blockers and what each delivers | `03-ticket-set-v1.png`, `04-ticket-set-v2.png` (iPad portrait, real Claude Code Orchestrator) |
| Reject sends the reason to the Orchestrator and shows a revised set | Real run: reason "add a how-to ticket" produced version 2 with a fourth, `writing` ticket (`04`, `events.txt`) |
| Approval creates Tickets in To do in dependency order; nothing runs yet | `05-board-tickets-in-to-do.png`; test `approval_creates_the_tickets_in_to_do_in_order_and_nothing_runs` checks no agent run starts |
| Tickets cannot start before approval | `pytest.txt`: no tickets exist before approval; a set proposed before the Spec is approved is rejected; approve without a pending set is refused |
| Screenshots | `01`-`05` |

The factory validates every proposed set in code (numbering, blockers only on earlier tickets, kind, risk,
acceptance criteria). An invalid set is bounced to the Orchestrator with the exact errors; after three bad
tries the factory stops and asks the Owner (tested).

Notes: the real run was done in two parts. The first part (interview, Spec, approval, first Ticket set) and the second
(send back, revised set, approval) used the same Feature on the same stack. Between them the e2e script was fixed:
it had clicked a stale Needs-you badge. While reviewing the final screenshot, the stale badge also showed up as a real UI
flaw (up to 4 s after a decision); fixed by refreshing Needs you immediately after a decision, and screenshot `05` was retaken.

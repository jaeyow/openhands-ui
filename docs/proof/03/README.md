# Ticket 03 proof

| Criterion | Result |
|---|---|
| Schema created by migration and survives restart | `pytest.txt`: schema/versioning test and the restart test (state survives; a pending reply is collected after a restart without starting a second run) |
| Redaction before storage and display | `pytest.txt`: token shapes, key=value, known secrets; test confirms nothing sensitive is in the stored events |
| Chat round-trips through the Orchestrator and is stored with the Feature | Real run: screenshots `01`-`05`, `events.txt`, `orchestrator-run-usage.txt` (real Claude Code Orchestrator, usage and cost recorded) |
| Events append-only; board shows the Feature with its status | Database triggers reject UPDATE/DELETE (tested); board shows the Feature with status "Active" |
| iPad-sized screenshots | `01`-`04` portrait (1032x1376), `05` landscape (1376x1032) |

Notes: the Orchestrator asks one question at a time, as the interview ticket (04) will rely on. Sending is blocked while it is replying (409).
Needs You and Feature Status transitions arrive in tickets 04 and 10.

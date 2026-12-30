# Ticket 11 proof

| Criterion | Result |
|---|---|
| All six tabs render with real data | Real run (omp Developer, Claude Code Reviewer and Verifier on the sandbox repo): `01-ticket.png`, `02-activity.png`, `03-changes.png`, `04-proof.png`, `05-stats.png`, `06-logs.png` (iPad portrait, full page) |
| Logs never show secrets (test with seeded tokens) | `pytest.txt`: tokens seeded in gate output and in agent events are redacted in Logs and Activity |
| Stats match the recorded Agent Runs | `test_stats_list_every_run_with_agent_model_tokens_cost_and_why`: agent, model, tokens by kind, cost, active time, and why that agent was chosen; `05-stats.png` |
| Usable by touch on an iPad-sized viewport | Tabs wrap and are 44 px tall; the table scrolls sideways; log sections are tap-to-open; screenshots at 1032 px wide |

Notes:
- Agent steps are kept in our own database: each ended run's event stream is saved (redacted) by the worker, so Activity and Logs still work if the agent server forgets the run (tested by clearing the fake server's runs). The 90-day deletion of raw log bodies is ticket 15.
- Changes shows only this ticket's commits (diff from the point where its clone started), capped at 200 KB with a "cut short" note.
- The chat dock floats over long full-page screenshots; on a real screen the page leaves room for it and it can be hidden.

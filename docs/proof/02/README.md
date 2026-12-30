# Ticket 02 proof

| Criterion | Result |
|---|---|
| Interface and fake covered by tests through the HTTP seam | `pytest.txt`: 27 passed (engine API tests with the scripted fake; adapter contract tests against a stand-in agent server) |
| Real-server check: trivial run on each profile with status, result, usage | `real-check.txt`: default, claude-code and omp all finished with `DONE`; Claude usage includes cache tokens (total 69,440 tokens, $0.10) |
| Claude Code authenticates by the factory passing its token | Proven in `real-check.txt` (the token was passed in the start request; without it the profile fails with "Authentication required") |
| Pause shows as pausing until the agent settles; interrupt stops at once; resume tolerates a conflict | `real-check.txt` and `pause-experiments.txt`. Finding: after a soft pause, resume answers 409 indefinitely (60 s tested); interrupt then resume works. The adapter now does this itself. |
| No OpenHands types outside the adapter package | `tests/test_boundary.py` |

Not covered: pause behaviour on Claude Code and the default agent (only omp was exercised). Ticket 10 checks them.

# Ticket 08 proof

| Criterion | Result |
|---|---|
| Preview starts and stops per Ticket on a configured port and its link is shown | `result.txt` (events: started on 3800, ready with HTTP 200, stopped; the port is free afterwards); tests check the sandbox command `PORT=<port> <run command>` and the Owner link; link shown on the Proof tab while the Preview runs |
| Verifier produces screenshots and a pass/fail verdict recorded as Proof | Real run: real Claude Code Verifier used a real headless browser against the running product; screenshots `05`, `06` and the stored files listed in `result.txt` |
| A failed verification returns the Ticket to the Developer | `pytest.txt`: `test_a_failed_verification_goes_back_to_the_developer_and_the_preview_is_stopped` (fake agents; real agents do not fail on demand) |
| Proof tab shows the evidence on an iPad-sized viewport | `05-proof-tab-ticket-1.png`, `06-proof-tab-ticket-2.png`, `07-proof-tab-text.png` (1032 px wide) |

Also covered by tests: a Preview that never responds fails the round with its own log and wastes no Verifier; an unclear verdict gets one fresh
Verifier then stops and cleans up; a Verifier that edits code is reverted; proof files cannot be read outside the workspaces; text proof is redacted when served.

Notes and limits:
- The Preview and the Verifier run in the agent sandbox, not on the factory host. The sandbox image therefore needs a headless browser (Chromium, or Playwright with a browser) for the Verifier; the machine used for these proofs already has Chromium.
- The Owner's Preview link is built from `FACTORY_PREVIEW_PUBLIC_URL_TEMPLATE` (default `http://localhost:{port}`); on the real server it must point at the tailnet name, and the agent container's preview port range must be reachable from it (ticket 14 covers the tailnet).
- The product for this run was a tiny Python web app on the `web-seed` branch of the throwaway sandbox repo (the Next.js sandbox arrives in ticket 16).
- The full-page screenshots show the chat dock floating over the page; on a real iPad the dock can be hidden.

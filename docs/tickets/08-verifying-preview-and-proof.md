# 08: Verifying with Preview and Proof

**What to build:** For each Ticket, the factory runs the Product's run command on the server as a Preview reachable on the tailnet. The Verifier (Claude Code) uses the Product in a headless browser against the Ticket's acceptance criteria. Screenshots, test output and logs are saved as Proof and shown in the Proof tab.

**Blocked by:** 07

**Status:** ready-for-agent

- [ ] Preview starts and stops per Ticket on a configured port and its link is shown
- [ ] Verifier produces screenshots and a pass/fail verdict recorded as Proof
- [ ] A failed verification returns the Ticket to the Developer
- [ ] Proof tab shows the evidence on an iPad-sized viewport
- [ ] Screenshots of the Proof tab

# 07: Test gate and Reviewing

**What to build:** When the Developer finishes, factory code runs the Product's build and test commands and requires them to pass. Then a separate Reviewer agent (Claude Code) reads the diff against the Ticket's acceptance criteria. Failures return to the Developer with details and count as a failed round.

**Blocked by:** 06

**Status:** ready-for-agent

- [ ] Failing tests block the move to Reviewing
- [ ] Reviewer feedback returns the Ticket to the Developer with the details
- [ ] Each failed round is recorded as an Event and counted
- [ ] Developer, Reviewer and Verifier are always separate runs
- [ ] Test output shown for pass and fail cases using the fake engine

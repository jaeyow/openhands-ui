# 22: Notify the Owner when something needs them

**What to build:** Nothing alerts the Owner today; `/api/needs-you` only lists waiting features. Send a push message (for example ntfy, over the tailnet or a configured URL) when a feature needs a decision or stops, and when a pull request is ready. This reverses the "no phone notifications" line in the spec, so update the spec.

**Blocked by:** 10 (Caps, pause, cancel, needs-you)

**Status:** ready-for-agent

- [ ] A configured notification target receives one message per new need (spec, tickets, stopped ticket, pull request), with a link to the right screen
- [ ] The same need is never sent twice, including after a restart
- [ ] With no target configured nothing is sent and nothing fails
- [ ] A failing target never stops a build
- [ ] `docs/spec.md` out-of-scope list updated
- [ ] Tests use a fake receiver

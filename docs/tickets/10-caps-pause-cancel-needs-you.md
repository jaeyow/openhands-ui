# 10: Caps, pause, cancel and Needs You

**What to build:** Caps on retries, time, tokens and money stop work and ask the Owner. The Owner can pause, cancel and resume. A Needs You indicator on every screen shows whenever anything waits on the Owner.

**Blocked by:** 08, 09

**Status:** ready-for-agent

- [ ] Each Cap triggers a stop with options (raise, change Route, abandon) and sets the Feature to waiting on me
- [ ] Pause shows pausing until settled; Cancel uses interrupt; Resume continues from where it stopped
- [ ] Abandon keeps history and branch
- [ ] Needs You appears on every screen and clears when resolved
- [ ] Tests cover each Cap using the fake engine

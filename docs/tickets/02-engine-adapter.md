# 02: Engine adapter

**What to build:** The factory can start a run on any of the three profiles (default, Claude Code, omp), read its status, final response, events and token/cost usage, send a follow-up message, pause, interrupt and resume, through one engine-neutral interface backed by the OpenHands agent server over REST. A scripted fake implements the same interface for tests.

**Blocked by:** 01

**Status:** ready-for-agent

- [ ] Interface and fake are covered by tests through the HTTP seam
- [ ] A real-server check starts a trivial run on each profile and records status, result and usage (Claude Code usage sums cache tokens)
- [ ] Claude Code runs authenticate by the factory passing its token per conversation
- [ ] Pause shows as pausing until the agent settles; interrupt stops at once; resume tolerates a short conflict
- [ ] No OpenHands types appear outside the adapter module

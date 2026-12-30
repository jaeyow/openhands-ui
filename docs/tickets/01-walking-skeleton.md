# 01: Walking skeleton

**What to build:** One `docker compose up` starts the factory (FastAPI backend and Next.js frontend) with a health page. Product, agent server address, model endpoints, commands and caps load from config. A test harness exercises the factory through its HTTP API with a scripted fake in place of the agent server.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Compose starts the factory from a clean checkout and the health page loads
- [ ] Config values come from a file/environment, and a missing required value fails with a clear message
- [ ] A test posts to the HTTP API using the fake engine and passes in CI-style local run
- [ ] Images build for both ARM64 and x86 (build output shown for the architecture available, with the other built via emulation or a documented command)
- [ ] README documents how to run and test

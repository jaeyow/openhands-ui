# 16: End-to-end proofs on the sandbox

**What to build:** The factory proves the Done criteria on `factory-sandbox`: this ticket first adds the sandbox's tiny Next.js app and tests, then runs a multi-ticket Feature with the browser closed, recovers a run after a reboot, and starts on both ARM64 and x86.

**Blocked by:** 12, 13, 14, 15

**Status:** ready-for-agent

- [ ] A multi-ticket Feature completes to a draft PR with the browser closed (logs and timestamps shown)
- [ ] A run is interrupted by a real server reboot and resumes correctly
- [ ] The stack starts on ARM64 and on x86 (or, if only one is available, the other is proven via emulation and stated plainly)
- [ ] Costs and tokens per ticket are visible in Stats
- [ ] Final report of what passed and anything that did not

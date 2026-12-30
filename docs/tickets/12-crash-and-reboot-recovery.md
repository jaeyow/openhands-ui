# 12: Crash and reboot recovery

**What to build:** The factory restarts automatically after a crash or server reboot and resumes. On startup the worker re-attaches to runs still going, collects finished ones and restarts missing ones from the last durable step, with no repeated or lost side effects.

**Blocked by:** 10

**Status:** ready-for-agent

- [ ] Compose restart policy brings services back after reboot
- [ ] Killing the backend mid-run and restarting loses no work and repeats no push or pull request (test with fake and recorded side effects)
- [ ] Side effects are recorded as intent before being performed and are idempotent
- [ ] Real-server check of resuming a run after backend restart
- [ ] Output shown for kill-and-restart scenarios at several points

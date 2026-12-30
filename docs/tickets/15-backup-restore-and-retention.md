# 15: Backup, restore and log retention

**What to build:** A scheduled job backs up a consistent database snapshot and proof files to an SSH/rsync target from config, nightly and after each completed Feature. A documented command restores. Raw log bodies are deleted after 90 days while records stay.

**Blocked by:** 03

**Status:** ready-for-agent

- [ ] Backup to a local SSH test target succeeds and restore recreates an equal database
- [ ] Backup runs nightly and after a completed Feature
- [ ] Log bodies older than 90 days are removed while their metadata remains (test with aged data)
- [ ] Secrets are redacted in backups of logs
- [ ] Restore command documented in the README

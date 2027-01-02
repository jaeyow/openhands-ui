# 26: The runner, views and GitHub client use the Feature's Product, not global settings

**What to build:** `runner.py`, `views.py` and `app.py` read `settings.product_repo`, `product_branch`, clone and push URLs, `install/build/test/run_command` and `pull_requests` directly, and `GitHubClient` is built once for one repo. Resolve these per Feature from its Product instead (a small `ProductConfig` passed in), and build the GitHub client per repository using the one account token. Nothing global about a Product may remain.

**Blocked by:** 25

**Status:** ready-for-agent

- [ ] Clone, branch, gate commands, preview run command, push and draft PR all use the Feature's Product
- [ ] The one `FACTORY_GITHUB_TOKEN` is used for every repository; agents still never see it (ADR 0003)
- [ ] The Orchestrator and agent prompts name the right repo and commands
- [ ] Two Features on two Products, built in one test run, touch only their own repositories
- [ ] Existing tests pass unchanged through the migrated Product

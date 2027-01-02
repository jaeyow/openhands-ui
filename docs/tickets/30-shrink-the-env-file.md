# 30: The env file holds machine settings and the one token only

**What to build:** With Products in the app, `FACTORY_PRODUCT_*`, `FACTORY_*_COMMAND` and `FACTORY_PULL_REQUESTS` are only read once, for the migration in ticket 25. Make them optional (no startup failure when absent), drop them from `.env.example` and `local.env.example`, and rewrite the README and `docs/getting-started.md` around Add Product.

**Blocked by:** 25, 27

**Status:** ready-for-agent

- [ ] Startup succeeds with no Product variables
- [ ] Example env files list only the agent server, Claude token, data folders, ports, Tailscale and `FACTORY_GITHUB_TOKEN`
- [ ] README and getting-started describe the new flow
- [ ] Config tests updated

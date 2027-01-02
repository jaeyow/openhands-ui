# 27: Add Product: use an existing repository or create a new one

**What to build:** The `/product` page and `CreateRepoForm` today create one repository and replace the Product. Replace them with an **Add Product** screen (ADR 0007): **Use an existing repository** (pick from the account's repositories or paste `owner/name`; check the branch has a commit; suggest install, build, test and run commands from the repo's files, editable) and **Create a new repository** (name, private or public, stack template, initial commit; reuse `create_product`). Either one adds a Product and leaves the others alone.

**Blocked by:** 25

**Status:** ready-for-agent

- [ ] `GET /api/github/repositories` lists the account's repositories (token never returned)
- [ ] Adding an existing repository checks the branch and detects commands (package.json, pyproject.toml); the Owner can edit them
- [ ] Creating a new repository makes the first commit and adds a Product; a clear message for a taken name or a token that may not create repositories
- [ ] The old single-Product create flow is gone; nothing replaces another Product
- [ ] Tests use the fake GitHub through the HTTP API

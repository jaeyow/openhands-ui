# 21: Create the product repository

**What to build:** The factory can only clone an existing `product_repo`. Let the Owner create a new GitHub repository (name, private or public, optional starter files) from the app, and set it as the product, so a brand new idea starts without leaving the factory. Uses the factory's own token; the token needs permission to create repositories.

**Blocked by:** 14 (Tailnet access and home screen app)

**Status:** ready-for-agent

- [ ] The Owner enters a name and the factory creates the repository and makes it the product
- [ ] An empty repository gets an initial commit so features can branch from it
- [ ] A clear message appears when the token cannot create repositories or the name is taken
- [ ] Nothing changes for an existing product; the token is never shown to agents
- [ ] Tests use the fake GitHub through the HTTP API

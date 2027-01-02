# 25: Products are database records; every Feature belongs to one

**What to build:** ADR 0007. Today one Product lives in `FACTORY_PRODUCT_*` settings plus a single-row `product` table. Make Products a table (name, repo, branch, clone and push URL, install, build, test and run commands, pull request mode, private flag) and give `features` a `product_id`. Add the store and the API: list, get, create, update, archive. On first start with no Products and `FACTORY_PRODUCT_*` set, create one Product from them and attach every existing Feature to it (migration, spec in ADR 0007).

**Blocked by:** none

**Status:** ready-for-agent

- [ ] New migration: `products` table, `features.product_id`, existing rows attached to the migrated Product
- [ ] `GET/POST /api/products`, `GET/PATCH /api/products/{id}`, archive instead of delete when Features exist
- [ ] Env-defined Product is migrated once; afterwards the old variables are ignored
- [ ] A database with Features and no env Product still starts (Products may be empty)
- [ ] Tests through the HTTP API, including migration of an old database

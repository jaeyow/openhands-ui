# 17: Ticket file importer

**What to build:** The Owner can load ticket files from a folder (such as `docs/tickets/`) onto the board as cards, using each file's title, blockers and acceptance criteria. The factory's own build tickets can then be watched on the board. This is a one-way, repeatable load that is separate from the Orchestrator's normal ticket creation.

**Blocked by:** 06 (Ticket runner)

**Status:** ready-for-agent

- [ ] Importing a folder of ticket files creates one card per file in To do, in dependency order
- [ ] Blockers and acceptance criteria from each file appear on the Ticket tab
- [ ] Re-running the import does not create duplicates, and updates changed files
- [ ] Imported cards are marked as imported, and the Owner must still start them (nothing runs automatically)
- [ ] A test imports the real `docs/tickets/` files through the HTTP API and checks the board
- [ ] Screenshot of the board with the imported tickets

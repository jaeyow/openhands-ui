# Ticket 17 proof

| Criterion | Result |
|---|---|
| Importing a folder of ticket files creates one card per file in To do, in dependency order | `run-log.txt` and `03-board-with-imported-tickets.png`: the repo's real `docs/tickets` folder imported through the UI as 17 cards, all in To do, nothing elsewhere; test `test_importing_the_real_ticket_folder_puts_cards_on_the_board` through the API |
| Blockers and acceptance criteria from each file appear on the Ticket tab | `test_every_real_ticket_file_parses` (e.g. ticket 16 is blocked by 12, 13, 14, 15 and has 5 criteria); the cards show "after 12, 13, 14, 15" |
| Re-running the import does not create duplicates, and updates changed files | `run-log.txt` (second import: 0 new, 0 updated, 17 unchanged); `test_importing_again_is_safe_and_picks_up_edits_without_touching_progress` (an edited file updates its card; a card already marked completed stays completed; a deleted file never deletes a card) |
| Imported cards are marked as imported, and the Owner must still start them | "imported" tag on every card; the feature sits in step `imported` with a banner and a **Start building** button; test `test_importing_runs_nothing_and_a_start_is_the_owners_decision` (no engine call at all until the Owner starts it; then the worker takes ticket 1 first) |
| A test imports the real `docs/tickets/` files through the HTTP API | yes, see above (the tests find the repo's own folder) |
| Screenshot of the board with the imported tickets | `03-board-with-imported-tickets.png`, plus `01-import-screen.png`, `02-imported.png` |

Safety: the importer only reads below the server's import location (`FACTORY_IMPORT_ROOT`); `../`, absolute paths outside it, empty folders, duplicate numbers, unknown blockers and malformed files are refused with a message naming the problem (tested).
Note: an imported feature is built in ticket order using the same gates as any other; the imported cards carry no routing hints, so by the rules code tickets go to Claude Code.

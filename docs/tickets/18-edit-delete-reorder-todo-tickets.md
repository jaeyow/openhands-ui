# 18: Edit, delete and reorder To do tickets

**What to build:** While a feature is being built, the Owner can change the title, description and acceptance criteria of a ticket that has not started, delete it, and move it earlier or later. The add-ticket form (already built) also lets the Owner pick blockers. Today these are not possible: only adding, retrying, cancelling and changing the agent exist.

**Blocked by:** 06 (Ticket runner)

**Status:** ready-for-agent

- [ ] A To do ticket can be edited and deleted through the HTTP API and the board; started tickets refuse both with a clear message
- [ ] Tickets can be reordered; a started or completed ticket cannot be moved ahead of one that is already done
- [ ] Ticket numbers stay unique and the whole-feature check still runs last
- [ ] Tests cover edit, delete, reorder, and refusal for started tickets
- [ ] Screenshot of the board showing edit and delete on a To do card

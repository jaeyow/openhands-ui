# Ticket 04 proof

| Criterion | Result |
|---|---|
| Questions arrive one at a time; answers and reasons stored as Events | Real run (screenshots `01`, `02`; `events.txt`): the Claude Code Orchestrator asked one question per message, each with a recommended answer. Every message and the send-back reason are Events. |
| Spec screen with Approve and Send back | `05-spec-screen-v1.png`, `06-send-back.png`, `08-spec-screen-v2.png` |
| Nothing proceeds until approval; a gate test proves it | `pytest.txt`: approve and send-back are refused (409) before a Spec exists; a Spec proposed at the wrong step is rejected; approving twice is refused |
| Needs You shows while the Spec waits | `04-needs-you-on-board.png` (header badge and board banner); cleared after approval in `09-approved-board.png` |
| Screenshots | `01`-`09`, iPad portrait |

Bug found by the real run and fixed (test added first): sending the Spec back while the Orchestrator was replying to a chat message failed with a server error *after* changing state, so the reason never reached the Orchestrator. It now refuses with 409 and changes nothing.

Note: the Orchestrator proposes the Spec through a marked block in its reply; factory code validates the step before storing anything. An unterminated block creates nothing and is never shown in the chat.

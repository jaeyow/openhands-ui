"""Actions the Orchestrator can propose. Only proposals: factory code validates and applies them.

An action is a marked block in the agent's reply:

    <factory-action name="propose_spec" title="Dark mode">
    ...raw markdown...
    </factory-action>
"""
import re
from dataclasses import dataclass, field

_BLOCK = re.compile(r'<factory-action\s+name="(?P<name>[a-z_]+)"(?P<attrs>[^>]*)>(?P<body>.*?)</factory-action>', re.S)
_ATTR = re.compile(r'(\w+)="([^"]*)"')


@dataclass(frozen=True)
class Action:
    name: str
    body: str
    attrs: dict[str, str] = field(default_factory=dict)


def parse_reply(reply: str) -> tuple[str, list[Action]]:
    """Split a reply into the text for the Owner and the proposed actions."""
    actions = [
        Action(m["name"], m["body"].strip(), dict(_ATTR.findall(m["attrs"])))
        for m in _BLOCK.finditer(reply)
    ]
    visible = _BLOCK.sub("", reply).strip()
    # An unterminated block means the agent was cut off: never show half a spec in the chat.
    visible = re.sub(r"<factory-action.*", "", visible, flags=re.S).strip()
    return visible, actions


def final_action(reply: str, name: str) -> Action | None:
    """The verdict of a Reviewer or Verifier: only the LAST block, and only if the reply ends with it.

    The first block cannot be trusted: a Developer could plant a fake `approve` block in code or a comment, and a
    Reviewer that quotes it would put it early in its reply. The genuine verdict is the closing line."""
    blocks = list(_BLOCK.finditer(reply))
    if not blocks:
        return None
    last = blocks[-1]
    if reply[last.end():].strip() or last["name"] != name:
        return None
    return Action(last["name"], last["body"].strip(), dict(_ATTR.findall(last["attrs"])))

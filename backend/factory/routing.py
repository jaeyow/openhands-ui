"""Which agent works a Ticket, and why. Pure rules; the reason is always recorded.

Policy (from the Owner):
- omp with Qwen4: writing, docs, small fixes, clear well-tested tasks.
- Claude Code: architecture, planning, hard bugs, unclear or risky changes (login, data, security).
- Unsure: Claude Code for code, Qwen4 for writing.
"""
from dataclasses import dataclass

from .engine import Profile


@dataclass(frozen=True)
class Route:
    profile: Profile
    reason: str


def route_ticket(ticket: dict) -> Route:
    risk, kind = ticket.get("risk", "none"), ticket.get("kind", "code")
    size, clarity = ticket.get("size", "medium"), ticket.get("clarity", "unclear")
    if risk != "none":
        return Route(Profile.CLAUDE_CODE, f"Claude Code: risky change ({risk})")
    if kind == "writing":
        return Route(Profile.OMP, "omp with Qwen4: writing task")
    if size == "small" and clarity == "clear":
        return Route(Profile.OMP, "omp with Qwen4: small, clear, testable code task")
    if size == "large":
        return Route(Profile.CLAUDE_CODE, "Claude Code: large change (architecture or a hard problem)")
    unsure = "unclear" if clarity != "clear" else "not small"
    return Route(Profile.CLAUDE_CODE, f"Claude Code: unsure ({unsure}), and unsure code defaults to Claude Code")

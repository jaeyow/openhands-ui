"""Parsing and validating a proposed Ticket set. Code, not the agent, decides if it is acceptable."""
import re
from dataclasses import dataclass, field

KINDS = ("code", "writing")
RISKS = ("none", "login", "data", "security")
SIZES = ("small", "medium", "large")
CLARITIES = ("clear", "unclear")
_HEAD = re.compile(r"^###\s+Ticket\s+(\d+)\s*:\s*(.+?)\s*$", re.M)


@dataclass
class PlannedTicket:
    seq: int
    title: str
    blocked_by: list[int] = field(default_factory=list)
    kind: str = "code"
    risk: str = "none"
    size: str = "medium"
    clarity: str = "unclear"
    what_to_build: str = ""
    acceptance: list[str] = field(default_factory=list)


class PlanError(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


def parse_ticket_set(markdown: str) -> list[PlannedTicket]:
    heads = list(_HEAD.finditer(markdown))
    if not heads:
        raise PlanError(["No tickets found. Use a '### Ticket N: Title' heading for each ticket."])
    tickets, errors = [], []
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(markdown)
        t = _parse_one(int(h.group(1)), h.group(2), markdown[h.end():end], errors)
        tickets.append(t)
    seqs = [t.seq for t in tickets]
    if seqs != list(range(1, len(tickets) + 1)):
        errors.append(f"Tickets must be numbered 1, 2, 3... in order (got {seqs}).")
    for t in tickets:
        for b in t.blocked_by:
            if b >= t.seq:
                errors.append(f"Ticket {t.seq}: may only be blocked by earlier tickets (got {b}).")
            elif b not in seqs:
                errors.append(f"Ticket {t.seq}: blocked by unknown ticket {b}.")
    if errors:
        raise PlanError(errors)
    return tickets


def _field(body: str, name: str) -> str | None:
    m = re.search(rf"^{name}\s*:\s*(.*)$", body, re.M | re.I)
    return m.group(1).strip() if m else None


def _parse_one(seq: int, title: str, body: str, errors: list[str]) -> PlannedTicket:
    t = PlannedTicket(seq=seq, title=title)
    blocked = (_field(body, "Blocked by") or "none").lower()
    if blocked not in ("none", ""):
        nums = re.findall(r"\d+", blocked)
        if not nums:
            errors.append(f"Ticket {seq}: 'Blocked by' must be 'none' or ticket numbers.")
        t.blocked_by = sorted({int(n) for n in nums})
    kind = (_field(body, "Kind") or "code").lower()
    risk = (_field(body, "Risk") or "none").lower()
    if kind not in KINDS:
        errors.append(f"Ticket {seq}: Kind must be one of {', '.join(KINDS)}.")
    if risk not in RISKS:
        errors.append(f"Ticket {seq}: Risk must be one of {', '.join(RISKS)}.")
    t.kind, t.risk = kind, risk
    t.size = (_field(body, "Size") or "medium").lower()
    t.clarity = (_field(body, "Clarity") or "unclear").lower()
    if t.size not in SIZES:
        errors.append(f"Ticket {seq}: Size must be one of {', '.join(SIZES)}.")
    if t.clarity not in CLARITIES:
        errors.append(f"Ticket {seq}: Clarity must be one of {', '.join(CLARITIES)}.")
    build = re.search(r"^What to build\s*:\s*(.*?)(?=^Acceptance criteria\s*:|\Z)", body, re.M | re.I | re.S)
    t.what_to_build = build.group(1).strip() if build else ""
    if not t.what_to_build:
        errors.append(f"Ticket {seq}: missing 'What to build'.")
    crit = re.search(r"^Acceptance criteria\s*:\s*(.*)\Z", body, re.M | re.I | re.S)
    t.acceptance = [re.sub(r"^[-*]\s*(\[.\]\s*)?", "", ln.strip()) for ln in (crit.group(1) if crit else "").splitlines()
                    if re.match(r"^\s*[-*]\s+", ln)]
    if not t.acceptance:
        errors.append(f"Ticket {seq}: needs at least one acceptance criterion as a '- ' bullet.")
    return t

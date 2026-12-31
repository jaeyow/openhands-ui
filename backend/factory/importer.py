"""Load ticket files (the `to-tickets` local format) as cards on the board. One-way, repeatable, never starts anything.

    # 06: Ticket runner
    **What to build:** ...
    **Blocked by:** 05 (Ticket set and approval)    (or: None (can start immediately))
    **Status:** ready-for-agent
    - [ ] Acceptance criterion
"""
import re
from dataclasses import dataclass, field
from pathlib import Path

from .store import Store

_HEAD = re.compile(r"^#\s+(\d+)\s*:\s*(.+?)\s*$", re.M)
_FIELD = re.compile(r"^\*\*([^*]+?):\*\*\s*(.*?)(?=^\*\*[^*]+?:\*\*|^- \[|\Z)", re.M | re.S)


class ImportError_(Exception):
    pass


@dataclass
class ImportedTicket:
    seq: int
    title: str
    body: str
    blocked_by: list[int] = field(default_factory=list)
    acceptance: list[str] = field(default_factory=list)
    source: str = ""


def parse_ticket_file(text: str, source: str) -> ImportedTicket:
    head = _HEAD.search(text)
    if not head:
        raise ImportError_(f"{source}: no '# NN: Title' heading")
    fields = {m.group(1).strip().lower(): m.group(2).strip() for m in _FIELD.finditer(text)}
    blocked = fields.get("blocked by", "none")
    numbers = [] if blocked.lower().startswith("none") else sorted({int(n) for n in re.findall(r"(?:^|[\s,;])(\d{1,3})(?=[\s,;(]|$)", blocked)})
    criteria = [re.sub(r"^- \[[ xX]\]\s*", "", ln.strip()) for ln in text.splitlines() if re.match(r"^\s*- \[[ xX]\]\s+\S", ln)]
    body = " ".join(fields.get("what to build", "").split())
    if not body:
        raise ImportError_(f"{source}: no '**What to build:**' section")
    return ImportedTicket(int(head.group(1)), head.group(2), body, numbers, criteria, source)


def resolve_folder(root: str, relative: str) -> Path:
    base = Path(root).resolve()
    folder = (base / relative).resolve()
    if folder != base and base not in folder.parents:
        raise ImportError_("That folder is outside the allowed import location.")
    if not folder.is_dir():
        raise ImportError_(f"No such folder: {relative}")
    return folder


def import_folder(store: Store, root: str, relative: str, title: str | None = None) -> dict:
    folder = resolve_folder(root, relative)
    files = sorted(folder.glob("*.md"))
    if not files:
        raise ImportError_("That folder has no ticket files (*.md).")
    parsed = [parse_ticket_file(f.read_text(), f"{relative}/{f.name}") for f in files]
    seqs = [t.seq for t in parsed]
    if len(set(seqs)) != len(seqs):
        raise ImportError_("Two files have the same ticket number.")
    for t in parsed:
        for b in t.blocked_by:
            if b not in seqs:
                raise ImportError_(f"{t.source}: blocked by ticket {b}, which is not in the folder.")
    source = str(folder)
    feature = store.feature_by_source(source)
    created = updated = unchanged = 0
    if feature is None:
        feature = store.create_imported_feature(title or f"Imported tickets: {relative}", source)
    existing = {t["seq"]: t for t in store.list_tickets(feature["id"])}
    deleted = store.deleted_ticket_numbers(feature["id"])  # the Owner deleted these cards: do not bring them back
    for t in sorted(parsed, key=lambda x: x.seq):
        row = existing.get(t.seq)
        if t.seq in deleted:
            unchanged += 1
        elif row is None:
            store.create_imported_ticket(feature["id"], t)
            created += 1
        elif store.update_imported_ticket(row, t):
            updated += 1
        else:
            unchanged += 1
    store.add_event("import.done", "owner", {"folder": relative, "created": created, "updated": updated,
                                              "unchanged": unchanged}, feature_id=feature["id"])
    return {"feature_id": feature["id"], "created": created, "updated": updated, "unchanged": unchanged,
            "tickets": len(parsed)}

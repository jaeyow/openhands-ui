"""Recognise an agent provider's usage limit ("You've hit your 5-hour limit, resets 2:50pm (UTC)")."""
import re
from datetime import datetime, timedelta, timezone

DEFAULT_WAIT = timedelta(minutes=30)
_LIMIT = re.compile(r"rate_limit|hit your .{0,30}limit|usage limit|rate limit", re.I)
_RESET = re.compile(r"resets?\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*\(?(UTC|GMT)?\)?", re.I)


def limit_reset(text: str, now: datetime) -> datetime | None:
    """If the text reports a usage limit, when to try again (aware UTC); otherwise None.

    A reset time we can read ("resets 2:50pm (UTC)") is used, plus a minute of margin; otherwise wait 30 minutes."""
    if not text or not _LIMIT.search(text):
        return None
    m = _RESET.search(text)
    if m and (m.group(4) or "").upper() in ("UTC", "GMT"):
        hour, minute, ampm = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
        if ampm == "pm" and hour < 12:
            hour += 12
        if ampm == "am" and hour == 12:
            hour = 0
        if 0 <= hour < 24 and 0 <= minute < 60:
            at = now.replace(hour=hour, minute=minute, second=0, microsecond=0) + timedelta(minutes=1)
            return at if at > now else at + timedelta(days=1)
    return now + DEFAULT_WAIT


_CONTEXT = re.compile(
    r"context[ _-]?(window|length)|maximum context|prompt is too long|too many tokens|token limit|"
    r"exceed\w* .{0,40}context|context .{0,40}exceed", re.I)


def context_exceeded(text: str) -> bool:
    """Did the agent stop because its conversation outgrew the model's context window?"""
    return bool(text and _CONTEXT.search(text))

"""
What is waiting on whoever lives here, as counts (28 Dec 2026).

A session starts cold. Its dedication tells it to go and ask: are there drafts
to review, what is due, is anything held. That is four or five calls before
the first word, and a session that skips them does not know a memory has been
held for a week waiting on a fact only it can settle. The Workbench is the one
door to every store, so it can ask them all once and say it in a line:

    GET /waiting   {"counts": {...}, "unknown": [...], "text": "..."}

and a carabiner's bookmark hook prints `text` under the letters line.

COUNTS, NEVER CONTENT. The line says how many and which tool opens them, the
way the bookmark says how many letters and never a letter. Looking is still
the session's choice.

IT MUST NOT HOLD THE DOOR. The hook runs at every session start with a short
timeout, so every store is asked at once and each gets a small budget. One
that does not answer in time, is switched off, or is from before the tool
existed is left out of the line and named in `unknown`: a count nobody could
get is not a zero.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any, Callable, Optional

BUDGET_SECONDS = 1.2


def _count(d: dict[str, Any]) -> int:
    return int(d.get("count") or 0)


# (key, the component tool that knows, its arguments, how to read a count from its answer, how the line says it)
ASKS: tuple[tuple[str, str, dict[str, Any], Callable[[dict[str, Any]], int], tuple[str, str]], ...] = (
    ("drafts", "list_drafts", {"status": "pending", "limit": 50}, _count,
     ("draft to review", "drafts to review")),
    ("rechecks", "facts_to_recheck", {}, _count,
     ("fact to recheck", "facts to recheck")),
    ("held", "held_memories", {}, _count,
     ("memory held for a fact", "memories held for a fact")),
    ("at_odds", "cores_at_odds", {}, _count,
     ("core at odds with a fact", "cores at odds with a fact")),
    ("due", "what_is_due", {}, lambda d: len(d.get("due") or []),
     ("promise due", "promises due")),
)


def _read(blocks: Any) -> Optional[dict[str, Any]]:
    """A component's answer as the dict it sent, or None."""
    for b in blocks or []:
        text = getattr(b, "text", None)
        if not text:
            continue
        try:
            got = json.loads(text)
        except ValueError:
            continue
        if isinstance(got, dict) and set(got) == {"result"} and isinstance(got["result"], str):
            try:
                got = json.loads(got["result"])               # a tool that wraps its answer
            except ValueError:
                return None
        return got if isinstance(got, dict) else None
    return None


async def _ask(hub: Any, tool: str, arguments: dict[str, Any], read: Callable[[dict[str, Any]], int],
               budget: float) -> Optional[int]:
    if hub is None or not hub.owns(tool):
        return None
    try:
        got = _read(await asyncio.wait_for(hub.call(tool, dict(arguments)), timeout=budget))
        return None if got is None or got.get("ok") is False else max(0, int(read(got)))
    except BaseException as exc:  # noqa: BLE001 - a count nobody could get is unknown, never an error at the door
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        return None


def line(counts: dict[str, int]) -> str:
    """The counts in a sentence, each with the tool that opens it."""
    parts = []
    for key, tool, _, _, (one, many) in ASKS:
        n = counts.get(key)
        if n:
            parts.append(f"{n} {one if n == 1 else many} ({tool})")
    if not parts:
        return "Nothing is waiting on you." if counts else ""
    return "Waiting on you: " + ", ".join(parts) + "."


async def waiting(hub: Any, budget: float = BUDGET_SECONDS) -> dict[str, Any]:
    got = await asyncio.gather(*(_ask(hub, tool, args, read, budget) for _, tool, args, read, _ in ASKS))
    counts = {key: n for (key, *_), n in zip(ASKS, got) if n is not None}
    unknown = [key for (key, *_), n in zip(ASKS, got) if n is None]
    return {"counts": counts, "unknown": unknown, "text": line(counts)}

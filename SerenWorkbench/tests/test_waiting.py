"""
What is waiting, as counts (seren_workbench.waiting, GET /waiting).

Pinned:
- every store is asked once, and the line names each count with the tool
  that opens it; nothing waiting is said plainly
- a store that is slow, down, switched off or from before the tool existed is
  left out of the line and named in `unknown`: unknown is never zero
- one slow store does not hold the others, or the door
- counts, never content
"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

from seren_workbench.waiting import line, waiting


class Hub:
    def __init__(self, answers, slow=(), missing=()):
        self.answers, self.slow, self.missing = answers, set(slow), set(missing)
        self.asked: list[tuple[str, dict]] = []

    def owns(self, name):
        return name not in self.missing

    async def call(self, name, arguments):
        self.asked.append((name, arguments))
        if name in self.slow:
            await asyncio.sleep(5)
        got = self.answers[name]
        if isinstance(got, Exception):
            raise got
        return [SimpleNamespace(text=json.dumps(got))]


ALL = {"list_drafts": {"count": 1, "drafts": [{"id": "d1", "summary": "SECRET WORDS"}]},
       "facts_to_recheck": {"count": 3, "facts": []},
       "held_memories": {"count": 2, "memories": []},
       "cores_at_odds": {"count": 0, "marks": 0, "cores": []},
       "what_is_due": {"due": [{"id": "i1"}], "standing": [{"id": "s1"}, {"id": "s2"}], "waiting": []}}


def test_every_store_is_asked_once_and_the_line_names_the_tools():
    hub = Hub(ALL)
    got = asyncio.run(waiting(hub))
    assert got["counts"] == {"drafts": 1, "rechecks": 3, "held": 2, "at_odds": 0, "due": 1} and got["unknown"] == []
    assert got["text"] == ("Waiting on you: 1 draft to review (list_drafts), 3 facts to recheck (facts_to_recheck), "
                           "2 memories held for a fact (held_memories), 1 promise due (what_is_due).")
    assert sorted(n for n, _ in hub.asked) == sorted(ALL), "each asked once"
    assert ("list_drafts", {"status": "pending", "limit": 50}) in hub.asked
    assert "SECRET" not in json.dumps(got), "counts, never content"
    assert "standing" not in got["text"], "a standing note is not a promise that has come due"


def test_nothing_waiting_is_said_plainly():
    quiet = {"list_drafts": {"count": 0}, "facts_to_recheck": {"count": 0}, "held_memories": {"count": 0},
             "cores_at_odds": {"count": 0}, "what_is_due": {"due": []}}
    assert asyncio.run(waiting(Hub(quiet)))["text"] == "Nothing is waiting on you."


def test_what_could_not_be_counted_is_unknown_and_never_zero():
    hub = Hub({**ALL, "facts_to_recheck": RuntimeError("Loci could not be reached"),
               "what_is_due": {"ok": False, "error": "no"}}, missing={"held_memories"})
    got = asyncio.run(waiting(hub))
    assert got["counts"] == {"drafts": 1, "at_odds": 0} and got["unknown"] == ["rechecks", "held", "due"]
    assert got["text"] == "Waiting on you: 1 draft to review (list_drafts)."
    assert ("held_memories", {}) not in hub.asked, "a Memory from before the tool is not asked for it"


def test_one_slow_store_does_not_hold_the_door():
    hub = Hub(ALL, slow={"facts_to_recheck"})
    loop = asyncio.new_event_loop()
    try:
        t0 = loop.time()
        got = loop.run_until_complete(waiting(hub, budget=0.2))
        took = loop.time() - t0
    finally:
        loop.close()
    assert took < 2.0 and got["unknown"] == ["rechecks"] and got["counts"]["drafts"] == 1


def test_nobody_reachable_says_nothing_at_all():
    got = asyncio.run(waiting(None))
    assert got == {"counts": {}, "unknown": ["drafts", "rechecks", "held", "at_odds", "due"], "text": ""}
    assert line({}) == "" and line({"drafts": 0}) == "Nothing is waiting on you."


def test_the_route_answers_through_the_real_app(make_client):
    client = make_client()
    r = client.get("/waiting")
    assert r.status_code == 200, r.text
    got = r.json()
    assert set(got) == {"counts", "unknown", "text"} and isinstance(got["text"], str)

"""
Tool revisions - changing a tool that is already live, through the gate.

Until 23 Dec 2026 "approval must never replace something that exists" had no
other half: a live tool could not gain a parameter, a header or a corrected
description except by somebody editing the installed file by hand. The first
tool that needed it (a seat key on two web tools) was refused by propose_tool
AND by a project revision, with the same sentence.

The claim these tests attack is the new one: approval never replaces
something SILENTLY. A revision may only touch the manifest it names; the
reviewer reads a difference the Workbench computed; nothing is live until it
is approved; the old file is kept; and a tool whose running changed comes
back switched off.
"""
from __future__ import annotations

import asyncio
import json
import textwrap

import pytest

from seren_workbench.config import WorkbenchConfig, DashboardConfig, ServicesConfig
from seren_workbench.proposals import ProposalError
from seren_meninges import ServerConfig, TlsConfig


BOARD_V1 = textwrap.dedent("""\
    schema_version: 1
    metadata:
      version: "0.2.0"
    configuration:
      base_url: http://127.0.0.1:9
    tools:
      - name: game_board
        description: The table as my seat sees it.
        parameters: []
        invoke:
          kind: web
          method: GET
          path: /board
      - name: game_act
        description: Take one action at the table.
        parameters:
          - name: action
            type: string
            required: true
            pattern: "[a-z_]{1,40}"
        invoke:
          kind: web
          method: POST
          path: /act
          body_template: '{"action": "{action}"}'
""")

# game_board: a parameter and a header (it RUNS differently).
# game_act:   only its description (words).
# game_seat:  new.
BOARD_V2 = textwrap.dedent("""\
    schema_version: 1
    metadata:
      version: "0.3.0"
    configuration:
      base_url: http://127.0.0.1:9
    tools:
      - name: game_seat
        description: My seat key.
        parameters:
          - name: hand
            type: string
            required: true
            pattern: "[a-z]{1,20}"
        invoke:
          kind: web
          method: POST
          path: /seat-key
          body_template: '{"hand": "{hand}"}'
      - name: game_board
        description: The table as my seat sees it.
        parameters:
          - name: seat_key
            type: string
            required: false
            pattern: "[A-Za-z0-9_-]{8,64}"
        invoke:
          kind: web
          method: GET
          path: /board
          headers:
            X-Seat-Key: "{seat_key}"
      - name: game_act
        description: Take one action at the table. The clocks are refused here.
        parameters:
          - name: action
            type: string
            required: true
            pattern: "[a-z_]{1,40}"
        invoke:
          kind: web
          method: POST
          path: /act
          body_template: '{"action": "{action}"}'
""")

OTHER = textwrap.dedent("""\
    schema_version: 1
    configuration:
      base_url: http://127.0.0.1:9
    tools:
      - name: somebody_elses_tool
        description: Belongs to a different manifest.
        parameters: []
        invoke:
          kind: web
          method: GET
          path: /other
""")


@pytest.fixture
def dirs(tmp_path):
    tools = tmp_path / "tools"; tools.mkdir()
    proposed = tools / "proposed"; proposed.mkdir()
    return tools, proposed


@pytest.fixture
def client(dirs, make_client):
    tools, _ = dirs
    return make_client(WorkbenchConfig(
        server=ServerConfig(), tls=TlsConfig(),
        dashboard=DashboardConfig(tools_dir=str(tools)),
        services=ServicesConfig(),
    ))


def _propose(client, manifest, **kw):
    from seren_workbench.models.tools.proposal_tools import propose_tool
    kw.setdefault("rationale", "The table grew seat keys and my tools cannot carry one.")
    return json.loads(asyncio.run(propose_tool(manifest=manifest, proposals=client.app.state.proposals, **kw)))


def _approve(client, pid):
    return client.post(f"/proposals/{pid}/approve")


def _names(client) -> set[str]:
    return {t["name"] for t in client.get("/tools").json()["tools"]}


def _enabled(client, name) -> bool:
    return client.app.state.tool_registry.is_enabled(name)


@pytest.fixture
def live(client):
    """BOARD_V1 proposed, approved and switched on: the thing to be revised."""
    r = _propose(client, BOARD_V1)
    assert r["ok"], r
    assert _approve(client, r["proposal_id"]).status_code == 200
    for n in ("game_board", "game_act"):
        assert client.app.state.tool_registry.enable_tool(n)
    return r["proposal_id"]


# ══ WHAT WAS BROKEN ════════════════════════════════════════════════════

def test_without_revises_a_live_name_is_still_refused_and_told_the_way(client, live):
    r = _propose(client, BOARD_V2)
    assert not r.get("ok")
    assert "already the name of a live tool" in r["error"]
    assert "revises" in r["error"], "the refusal has to name the door that does work"


# ══ PROPOSING A REVISION ═══════════════════════════════════════════════

def test_a_revision_is_staged_with_a_difference_nobody_wrote(client, live):
    r = _propose(client, BOARD_V2, revises=live)
    assert r["ok"], r
    ch = r["changes"]
    assert r["revises"] == live
    assert ch["added"] == ["game_seat"] and ch["removed"] == [] and ch["unchanged"] == []
    by = {c["tool"]: c for c in ch["changed"]}
    assert by["game_board"]["runs_changed"] is True
    assert any(l.startswith("+ parameter seat_key") and "optional" in l for l in by["game_board"]["lines"])
    assert any("invoke.headers: + X-Seat-Key" in l for l in by["game_board"]["lines"])
    assert by["game_act"] == {"tool": "game_act", "runs_changed": False, "lines": ["description reworded"]}
    assert ch["manifest"] == ['metadata.version: "0.2.0" → "0.3.0"']


def test_staging_a_revision_changes_nothing_that_is_live(client, live, dirs):
    tools, _ = dirs
    before = (tools / f"proposed-{live}.yaml").read_text()
    _propose(client, BOARD_V2, revises=live)
    client.post("/tools/manifests/reload")
    assert (tools / f"proposed-{live}.yaml").read_text() == before
    assert "game_seat" not in _names(client)
    assert _enabled(client, "game_board") and _enabled(client, "game_act")


def test_a_revision_may_reuse_its_own_names_and_no_others(client, live):
    r = _propose(client, OTHER)
    assert _approve(client, r["proposal_id"]).status_code == 200

    thief = BOARD_V2.replace("name: game_seat", "name: somebody_elses_tool")
    r = _propose(client, thief, revises=live)
    assert not r.get("ok") and "somebody_elses_tool" in r["error"] and "live tool" in r["error"]

    builtin = BOARD_V2.replace("name: game_seat", "name: propose_tool")
    r = _propose(client, builtin, revises=live)
    assert not r.get("ok") and "propose_tool" in r["error"]


def test_a_revision_has_to_be_of_something_and_change_something(client, live):
    r = _propose(client, OTHER, revises=live)
    assert not r.get("ok") and "shares no tool" in r["error"]

    r = _propose(client, BOARD_V1, revises=live)
    assert not r.get("ok") and "changes nothing" in r["error"]

    # the same manifest with only whitespace and comments moved is still nothing
    r = _propose(client, "# a comment\n" + BOARD_V1.replace("parameters: []", "parameters:   []"), revises=live)
    assert not r.get("ok") and "changes nothing" in r["error"]


def test_only_an_installed_tool_manifest_can_be_revised(client, live):
    r = _propose(client, BOARD_V2, revises="prop_0000000000")
    assert not r.get("ok") and "not found" in r["error"]

    pending = _propose(client, OTHER)
    r = _propose(client, OTHER.replace("Belongs", "Still belongs"), revises=pending["proposal_id"])
    assert not r.get("ok") and "not an installed tool manifest" in r["error"]


def test_one_revision_of_a_manifest_at_a_time(client, live):
    first = _propose(client, BOARD_V2, revises=live)
    assert first["ok"]
    r = _propose(client, BOARD_V2.replace("My seat key.", "My own seat key."), revises=live)
    assert not r.get("ok") and first["proposal_id"] in r["error"]


# ══ APPROVING ══════════════════════════════════════════════════════════

def test_approval_keeps_the_old_file_installs_the_new_and_says_so(client, live, dirs):
    tools, _ = dirs
    rev = _propose(client, BOARD_V2, revises=live)["proposal_id"]
    resp = _approve(client, rev)
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert (tools / f"proposed-{rev}.yaml").read_text() == BOARD_V2, "the bytes reviewed are the bytes installed"
    assert not (tools / f"proposed-{live}.yaml").exists()
    kept = list((tools / "superseded").glob(f"proposed-{live}.*.yaml"))
    assert len(kept) == 1 and kept[0].read_text() == BOARD_V1, "moved, not deleted"

    store = client.app.state.proposals
    old, new = store.get(live), store.get(rev)
    assert new.status == "approved" and new.installed_as == f"proposed-{rev}.yaml"
    assert old.status == "approved" and old.revised_by == rev and old.installed_as.startswith("superseded/")
    assert {"game_seat", "game_board", "game_act"} <= _names(client)
    assert body["revision"] == {"switched_off": ["game_seat", "game_board"], "kept_switch": ["game_act"], "removed": []}


def test_the_second_gate_holds_for_what_runs_differently(client, live):
    """game_board was ON and now takes a new parameter and sends a new header:
    off until a person says otherwise. game_act only had its words changed: it
    keeps its switch. game_seat is new: off, like any new tool."""
    rev = _propose(client, BOARD_V2, revises=live)["proposal_id"]
    assert _approve(client, rev).status_code == 200
    assert _enabled(client, "game_board") is False
    assert _enabled(client, "game_seat") is False
    assert _enabled(client, "game_act") is True

    client.post("/tools/manifests/reload")          # and a reload does not undo it
    assert _enabled(client, "game_board") is False and _enabled(client, "game_act") is True


def test_a_tool_switched_off_before_a_words_only_change_stays_off(client, live):
    client.app.state.tool_registry.disable_tool("game_act")
    rev = _propose(client, BOARD_V2, revises=live)["proposal_id"]
    assert _approve(client, rev).status_code == 200
    assert _enabled(client, "game_act") is False, "keeping a switch means keeping it, on or off"


def test_the_kept_manifest_is_never_loaded(client, live, dirs):
    """superseded/ sits inside tools_dir and is safe only because the loader's
    glob is non-recursive. Same property the staging folder rests on."""
    tools, _ = dirs
    head, rest = BOARD_V1.split("  - name: game_board\n")
    only_act = head + rest[rest.index("  - name: game_act\n"):]
    assert "game_board" not in only_act and "game_act" in only_act
    rev = _propose(client, only_act.replace("Take one action", "Take just one action"), revises=live)
    assert rev["ok"], rev
    assert rev["changes"]["removed"] == ["game_board"]
    assert _approve(client, rev["proposal_id"]).status_code == 200
    client.post("/tools/manifests/reload")
    assert "game_board" not in _names(client), "removed by the revision, and not brought back by the kept file"
    assert "game_act" in _names(client)


def test_approval_is_refused_when_the_installed_file_moved_under_the_diff(client, live, dirs):
    tools, _ = dirs
    rev = _propose(client, BOARD_V2, revises=live)["proposal_id"]
    installed = tools / f"proposed-{live}.yaml"
    installed.write_text(BOARD_V1.replace("The table as my seat sees it.", "Edited by hand after the proposal."))

    resp = _approve(client, rev)
    assert resp.status_code == 409 and "no longer the difference" in resp.json()["error"]
    assert installed.exists() and not (tools / f"proposed-{rev}.yaml").exists()
    assert client.app.state.proposals.get(rev).status == "pending"


def test_a_revised_manifest_is_revised_again_through_the_new_one(client, live):
    rev = _propose(client, BOARD_V2, revises=live)["proposal_id"]
    assert _approve(client, rev).status_code == 200

    r = _propose(client, BOARD_V2.replace("My seat key.", "My own seat key."), revises=live)
    assert not r.get("ok") and rev in r["error"], "the old id says where the manifest lives now"

    r = _propose(client, BOARD_V2.replace("My seat key.", "My own seat key."), revises=rev)
    assert r["ok"] and r["changes"]["changed"] == [{"tool": "game_seat", "runs_changed": False, "lines": ["description reworded"]}]


# ══ THE REVIEW LOOP ════════════════════════════════════════════════════

def test_a_rejected_revision_leaves_everything_live_and_can_be_answered(client, live, dirs):
    tools, _ = dirs
    rev = _propose(client, BOARD_V2, revises=live)["proposal_id"]
    r = client.post(f"/proposals/{rev}/reject", json={"critique": "The header should be X-Seat."})
    assert r.status_code == 200
    assert (tools / f"proposed-{live}.yaml").read_text() == BOARD_V1
    assert _enabled(client, "game_board")

    again = _propose(client, BOARD_V2.replace("X-Seat-Key", "X-Seat"), revises=live, supersedes=rev)
    assert again["ok"] and again["attempt"] == 2
    assert client.app.state.proposals.get(rev).status == "superseded"


def test_the_reviewer_is_handed_both_manifests(client, live):
    rev = _propose(client, BOARD_V2, revises=live)["proposal_id"]
    d = client.get(f"/proposals/{rev}").json()
    assert d["manifest"] == BOARD_V2 and d["previous_manifest"] == BOARD_V1
    assert d["title"] == "revision of game_board, game_act"
    by = {e["tool"]: e for e in d["effects"]}
    assert by["game_seat"]["change"] == "added"
    assert by["game_board"]["change"] == "changed" and by["game_board"]["runs_changed"] is True
    assert by["game_act"]["change"] == "changed" and by["game_act"]["runs_changed"] is False

    assert _approve(client, rev).status_code == 200
    assert client.get(f"/proposals/{rev}").json()["previous_manifest"] == BOARD_V1, "still readable from where it was kept"


def test_a_configuration_change_reaches_every_tool_in_the_manifest(client, live):
    moved = BOARD_V1.replace("http://127.0.0.1:9", "http://127.0.0.1:10")
    r = _propose(client, moved, revises=live)
    assert r["ok"], r
    assert r["changes"]["manifest"] == ['configuration.base_url: "http://127.0.0.1:9" → "http://127.0.0.1:10"']
    assert all(c["runs_changed"] for c in r["changes"]["changed"])
    assert {c["tool"] for c in r["changes"]["changed"]} == {"game_board", "game_act"}, "an address is what runs"


# ══ AS A PROJECT'S NEED ════════════════════════════════════════════════

def test_a_project_revision_can_carry_a_tool_revision(client, live, tmp_path):
    store = client.app.state.proposals
    ws = tmp_path / "ws"; ws.mkdir()
    proj = store.propose_project(name="the-table", title="The table", plan="## What\nA table.\n",
                                 rationale="So we can play.", workspace=str(ws))
    assert _approve(client, proj.id).status_code == 200

    with pytest.raises(ProposalError, match="already the name of a live tool"):
        store.propose_revision("the-table", "seat keys", needs=[
            {"kind": "tool", "manifest": BOARD_V2, "rationale": "seat keys"}])

    rev = store.propose_revision("the-table", "The tools need to carry a seat key.", needs=[
        {"kind": "tool", "manifest": BOARD_V2, "rationale": "seat keys", "revises": live}])
    child = next(c for c in store.list("pending") if c.parent == rev.id)
    assert child.revises == live and child.for_project == "the-table"
    assert child.changes["added"] == ["game_seat"]

    assert _approve(client, rev.id).status_code == 200          # the contract
    assert "game_seat" not in _names(client), "agreeing to the project's change is not installing its tool"
    assert _approve(client, child.id).status_code == 200        # the tool revision, on its own
    assert "game_seat" in _names(client) and _enabled(client, "game_seat") is False

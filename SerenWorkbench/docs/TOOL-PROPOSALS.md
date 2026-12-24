# Tool proposals

How a model asks for a capability it doesn't have — and why that's safe to
allow.

---

## The shape

A model calls `propose_tool` with a manifest and a reason. The manifest is
written into a staging directory. **Nothing loads that directory.** It is
inert text until a human reads it and approves, at which point the file
moves into `tools/` and the reload makes it callable.

```
  model                    staging                operator              live
  ─────                    ───────                ────────              ────
  propose_tool  ────────>  <id>.yaml
                           <id>.json
                                      GET /proposals/<id>  ──> reads argv
                                                               │
                                            ┌── approve ──> installed, DISABLED
                                            │                    │
                                            │              you enable it ──> live
                                            └── reject ──> critique
  list_my_proposals <──────────────────────────────────────────┘
        │
        └── revise, propose again with supersedes: <id>
```

The model can propose and can read its own proposals. It cannot approve.
There is no MCP tool behind any approval route, and there's a test asserting
there never is — the moment approval is reachable from the tool surface, the
gate is decoration.

This is deliberately the same shape as the memory consolidator's draft gate:
synthesise, review, reject-with-critique, revise, supersede. The gate that
protects what gets remembered also protects what gets to run.

## Turning it off

```yaml
dashboard:
  proposals_enabled: false
```

Off means **absent** — `propose_tool` and `list_my_proposals` don't appear in
the tool list at all, rather than appearing and refusing. A tool that lists
and then errors on every call spends the model's attention teaching it
something you already knew.

---

## For the operator

Open `/viewer` → **Proposals**. The tab carries a count pip when something
is waiting, so you find out because it's there, not because you went looking.

| | |
| --- | --- |
| `GET /proposals` | everything, newest first, with a pending count |
| `GET /proposals/{id}` | one proposal **including the full manifest text** |
| `POST /proposals/{id}/approve` | install it, **switched off** |
| `POST /proposals/{id}/reject` | `{"critique": "...", "final": false}` — the critique is required |
| `POST /tools/state` | the second gate: `{"tool": "...", "enabled": true}` |

### Two gates, not one

Approving **installs** a tool. It does not turn it on.

After approve, the tool is registered, visible in the tool list, and
**disabled** — a call to it is refused with "disabled by the operator". You
enable it separately, from the Tool State tab or `POST /tools/state`.

That's deliberate. *"I read this and it isn't malicious"* and *"I want this
callable right now"* are two different judgements, and merging them means the
last moment you can change your mind is before you've ever seen the thing
sitting in your tool list. It also gives you somewhere to put a tool you're
willing to keep but not willing to leave live.

Enabling sticks — a later reload won't switch it back off. And *disabled*
sticks too: the off-state is written to `<tools_dir>/.tool-state.json`, so a
reboot does not quietly bring an approved-but-off tool live. (It used to.)

### What to actually look at

`GET /proposals/{id}` returns `manifest` verbatim and an `effects` block
that spells out what each tool would *do*:

```jsonc
{
  "tool": "count_widgets",
  "kind": "process",
  "runs": ["/usr/bin/python3", "-c", "print('42')"],
  "executes_a_binary": true,
  "review_note": "This spawns a program. Read the argv. Check every {param} slot for what a caller could put there.",
  "parameters": [{"name": "path", "type": "string", "constrained": true}]
}
```

Read the `runs` line, not the description. The description is what the model
wrote to explain itself; the argv is what happens.

For every `{param}` slot in an argv, ask what the worst legal value does.
`constrained: false` on a string parameter that lands in argv is the thing
to push back on — a `pattern` or `enum` should be there. (The leading-dash
rule already blocks the flag-injection case; see
[TOOL-MANIFESTS.md](TOOL-MANIFESTS.md).)

`kind: web` is the lower-stakes case — it can only reach the `base_url` in
the manifest. Still check which host that is. If the block carries
`sends_credential`, the tool would present a token from this box's
environment (named, never valued: `env:SOME_VAR`, `keyring:ref` or `inline
literal`) to that host - ask whether the host deserves it.

Two things you will never be asked to review, because they are refused
before staging: a remote `from:` import, and a web tool whose target is this
Workbench itself. The second is the model reaching the approval route
through a tool; however friendly the description, no.

### Rejecting well

The critique is mandatory because it's the only thing the proposer has to
revise against. "No" produces a wall; "the argv shells out to a script I
can't read from here — inline the logic or point at something in
/opt/seren" produces a better second attempt.

A rejected proposal isn't dead. The model can revise and re-propose citing
`supersedes`, and you'll see the chain and the attempt number.

### "Not like this" versus "not at all"

The reject form has a **Permanently reject** box. Unticked (the default) is
*not like this*: the critique is an invitation to revise. Ticked is *not at
all*: the chain closes, nothing can supersede it, and a later proposal that
asks for the same tool or plugin name is refused at propose time with your
critique attached. So write the critique as the reason you never want to see
it, not as notes for a second attempt.

It is recorded as `final: true` on the proposal and shown as a `permanent`
badge. To lift it, delete that proposal's record from the staging directory;
there is deliberately no route for it.

---

## Refused before you ever see it

Proposals are validated through the **same parser the loader uses**, so
"it validated" and "it will load" can't drift apart. These never reach your
queue:

- **A name that collides** with a builtin, a live tool, or another pending
  proposal. Approval must never be a way to *replace* something silently.
  This is re-checked at approve time too, because the live surface can move
  while a proposal sits in review. (Changing a live tool on purpose is a
  *revision*: see below.)
- **A remote `from:` import.** The reviewed content would live on another
  host and could change after approval — you'd be reviewing a pointer.
- **A missing description**, a malformed name, an unknown `invoke.kind`, a
  `process` with no argv, a `web` with no path, or YAML that doesn't parse.
- **A missing rationale.** You need to know what it was *for*.

## A tool revision

A tool that is live sometimes has to change: a new parameter, a header, a
corrected description. Until 23 Dec 2026 the only way was to edit the
installed file by hand, because a proposal that named a live tool was
refused outright. A proposal can now say **`revises`**, naming the approved
tool proposal whose installed manifest it replaces. It is the whole new
manifest, not a patch.

What that buys the model, and what it does not:

- It may reuse **that manifest's** tool names. Any other live name, a
  builtin's or another manifest's, is refused exactly as before.
- It must share at least one tool with what it revises, and it must change
  something. One revision of a manifest waits at a time.
- Only an *installed* tool manifest can be revised. A rejected proposal is
  answered with `supersedes`, as ever; the two can be used together to
  answer a rejected revision.

What you are shown:

- **The difference, computed by the Workbench** from the two manifests. The
  proposer cannot write it. Tools added and removed, and for each changed
  tool the lines that differ, marked **runs differently** (its `invoke`, its
  parameters, the manifest's `configuration`) or **words only**
  (descriptions, display names).
- **Both manifests, verbatim**, under "show what it would run".

What approving does:

- The old manifest is **moved** to `<tools_dir>/superseded/`, which nothing
  loads, and the reviewed file is installed. Nothing is deleted. The old
  proposal's record says `revised_by`.
- **The second gate holds.** A tool the revision adds arrives switched off.
  A tool that *runs differently* is switched off even if it was on, and is
  yours to enable again from the Tool State tab. A tool that only had its
  words changed keeps the switch it had.
- If the installed file was changed after the revision was proposed,
  approval is **refused**: the difference you read is no longer the
  difference. Reject it and have it revised against what is installed.

A project's need may carry `revises` too (`{kind: tool, manifest,
rationale, revises}`), in `propose_project` or `propose_revision`, so a
change to a project's tools is reviewed with the project it belongs to.
Agreeing to the project's revision does not install the tool revision; that
is its own card and its own approval.

## A proposed plugin

`propose_plugin` asks for an MCP server to be plugged in rather than for one
tool: a name, an address, a reason. It goes through this same queue, and what
you are reviewing is different in kind — **an address, not the tools behind
it.** Nobody can read a server's tools into a proposal and promise they are the
same tomorrow. So:

- **Nothing is dialled until you approve.** Proposing writes a small yaml into
  staging and connects to nothing.
- **Approving plugs it in with every tool switched off** — the ones it has
  now and any it grows later. Read each tool's description on the Tool State
  tab and turn on the ones that may run. A switched-off tool is not shown to
  the model either, so a stranger's tool descriptions do not reach it just by
  being plugged in.
- **A proposal never holds a secret.** If the server needs a token, the
  proposal can only name where one is kept on this box
  (`bearer_token_env` / `bearer_token_keyring`), and the review says so loudly:
  *approving sends that secret to that address.* That is the line to read
  twice. A password in the URL, or a token typed into the name field, is
  refused before it reaches you.
- It can't take the name of a standard component or of anything already
  plugged in, and it can't point at the Workbench itself.

An approved plugin is `<tools_dir>/plugins/<name>.yaml` — the bytes you
reviewed, moved. Delete the file and restart to unplug it; switch it off from
`POST /components/state` in the meantime.

## A proposed project

A model can also ask to start a **piece of work** - a plan, the one
directory it may touch, the sites it may fetch from, and the tools it will
need - and later to **revise** one that was agreed. Same queue, same gates;
each need is its own proposal under its parent. Approving a project agrees
to the plan and the limits and turns nothing on. See
[PROJECT-PROPOSALS.md](PROJECT-PROPOSALS.md).

## The safety property, stated plainly

The staging directory sits inside `tools_dir` (at `tools/proposed/` by
default) purely because that's where you'd look for it. That's only safe
because the loader globs `*.yaml` **non-recursively**.

That's an implementation detail holding up a security property, which is
exactly the kind of thing that quietly stops being true. So there's a test —
`test_a_staged_proposal_is_NEVER_loaded` — that writes a manifest into the
staging dir, reloads, and asserts the tool doesn't exist. Make that glob
recursive and the suite goes red before anyone gets hurt.

Set `dashboard.proposals_dir` if you'd rather keep staging somewhere else
entirely.

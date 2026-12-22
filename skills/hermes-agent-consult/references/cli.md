# hermes CLI for non-interactive use

Everything here is about driving `hermes` from inside another agent. Interactive
`hermes` / `hermes chat` needs a TTY and will hang under an agent harness — never
launch it.

Flag surface changes over time. `hermes --help` and `hermes <sub> --help` are the
source of truth; treat the tables below as the shape, not a frozen contract.

## The flags that matter

| Flag | Effect |
|---|---|
| `-z, --oneshot <prompt>` | Send one prompt, print **only** the final response text to stdout. No banner, spinner, tool previews, or session-id line. Approvals auto-bypassed. The prompt must immediately follow `-z`. |
| `chat --oneshot -Q --query-file -` | Read a single prompt verbatim from stdin (`-`) or a file, with no shell expansion or `ARG_MAX` limit. Preferred for diffs and runbooks. |
| `--usage-file <path>` | One-shot only (`hermes -z`). Writes a JSON usage report after a run that reached the provider, including a failed one. Not written for preflight errors. |
| `-t, --toolsets <list>` | Comma-separated toolsets for this run. `-t memory` restricts tool execution to memory tools (recommended for lookups and untrusted-input reviews). An invalid name is a hard error (exit 2). |
| `--in <dir>` | Change into `<dir>` before starting (avoids manual `cd <repo> &&`). |
| `--reasoning <level>` | Override reasoning effort (`none`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max`, `ultra`). |
| `-m, --model <model>` | Per-invocation model override. |
| `--provider <name>` | Per-invocation provider override. |
| `-s, --skills <list>` | Preload skills into the session. |
| `--accept-hooks` | Non-interactively accept workspace hooks in headless runs. |
| `--max-turns <n>` / `--run-budget <sec>` | `hermes chat` only. Bound tool turns and wall-clock runtime. |
| `--source <name>` | `hermes chat` only. Tag session source so scripted probes are easy to filter/prune. |
| `--ignore-rules` | Skip auto-injection of `AGENTS.md`, `SOUL.md`, memory, and preloaded skills. This drops **memory injection too**, so never use it for a memory question — it is for asking a context-free question of the bare model. |
| `--safe-mode` | Disable all customization (config, rules, plugins, MCP). Troubleshooting only. |
| `-w, --worktree` | Run in an isolated git worktree. Relevant only if you let it do work, which you generally should not. |

`-c` / `--continue` and `-r` / `--resume` exist for interactive use, but do **not**
carry context into a `-z` run — verified: a `-z` follow-up after `-c` answers with
no prior history. Treat every one-shot as a cold start.

Toolset names come from `hermes tools list` (built-ins are plain names like
`web`, `memory`, `terminal`, `file`; MCP tools use `server:tool`).

## Success detection

Two distinct failure classes, and they need different checks.

**Preflight failures exit nonzero and write no usage report.** Argparse errors, an
invalid `--toolsets` value, and similar bad invocations fail before any inference:

```console
$ hermes -t nosuchtoolset --usage-file /tmp/u.json -z 'hi'; echo $?
hermes -z: --toolsets did not contain any valid toolsets.
2
$ ls /tmp/u.json
ls: cannot access '/tmp/u.json': No such file or directory
```

**Some provider failures exit 0** and print the error text to stdout as the
"answer":

```console
$ hermes -m <bad-model> -z 'hi'; echo $?
HTTP 400: {"detail":"The '<bad-model>' model is not supported …"}
0
```

That is the dangerous case: it looks like a successful consult. The report *is*
written here, with `completed: false`, `failed: true`, and `model: null`. Failures
that produce no response text exit nonzero instead. So check both signals:

```bash
usage_file=$(mktemp)
out_file=$(mktemp)
trap 'rm -f "$usage_file" "$out_file"' EXIT

timeout 60 hermes -t memory --usage-file "$usage_file" -z "<query>" > "$out_file"
rc=$?
if [ "$rc" -ne 0 ] || [ ! -s "$out_file" ] || ! jq -e '.completed == true and .failed == false' "$usage_file" >/dev/null 2>&1; then
  echo "hermes consult failed — fall back to asking the user"
fi
```

Report fields include `completed`, `failed`, `model`, `provider`, `session_id`,
`api_calls`, token counts, and `estimated_cost_usd`.

Also treat as failure:

- empty stdout
- output that starts with `HTTP <code>` or otherwise reads as a provider error
- a `timeout`-killed run (always wrap consults: `timeout 60` for memory lookups,
  `timeout 240` for reviews/tool-use)

## Latency budget

Measured on a warm machine, memory-only lookups land around 10 seconds; a run
that pulls in the web or the shell takes considerably longer and is unbounded in
the worst case. Pick timeouts accordingly: `timeout 60` for a memory lookup,
`timeout 240` for a review, and always have a fallback path when it fires.

## Memory layout

Built-in memory is two Markdown files in the active profile's `memories/` dir:

| Profile | Path |
|---|---|
| default | `~/.hermes/memories/` |
| named `<name>` | `~/.hermes/profiles/<name>/memories/` |
| `HERMES_HOME` set | `$HERMES_HOME/memories/` |

Check `hermes profile list` for the active profile before grepping, so you do not
verify the wrong one.

| File | Holds |
|---|---|
| `MEMORY.md` | Learned facts about systems, projects, decisions. Entries separated by a `§` line. |
| `USER.md` | The user profile. |

Both are always active; `hermes memory status` shows injection state and whether
an external provider (honcho, mem0, …) is configured on top.

Reading these files directly is a legitimate fast path when you only need to know
*whether* a fact exists — it costs nothing and skips inference. **Writing** should
go through `hermes -t memory -z "Remember: …"`: the memory tool enforces the size
limits and makes targeted, atomic edits, where a hand-append can duplicate or
contradict an existing entry. Hand-edit only to undo a bad entry, and tell the
user you did.

`hermes journey --json` dumps the memory/skill graph as JSON (nodes with `id`,
`kind`, `timestamp`, `useCount`) — memory nodes are derived from those Markdown
chunks — and `hermes journey list` / `delete <id>` manage individual nodes.
(Do not run `hermes journey edit <id>` from an agent: it opens `$EDITOR` on a
TTY and will hang.)

## Session hygiene

Every `-z` run is recorded in the session store.

```bash
hermes sessions list                 # Preview / Workspace / Last Active / Src / ID
hermes sessions delete <id> -y       # remove one, no confirmation prompt
hermes sessions prune --help         # bulk, filterable by age/source/title
```

Occasional consults need no cleanup. If you scripted a batch of probes or test
runs, delete them so the user's `sessions list` stays readable — `Src` is `cli`
and `Workspace` is the CWD basename, which makes your own runs easy to spot.

## Other subcommands worth knowing

Read-only, safe to run from an agent:

| Command | Use |
|---|---|
| `hermes memory status` | Is memory injection on, which provider |
| `hermes tools list` | Valid `-t` toolset names, enabled/disabled per platform |
| `hermes status` | Component status |
| `hermes doctor` | Config + dependency check |
| `hermes project list` | Named multi-folder workspaces |
| `hermes kanban list` | Shared task board state |
| `hermes sessions list` | Recent sessions |

Do not run `update`, `uninstall`, `config set`, `memory reset`, `gateway`,
`dashboard`, `serve`, `setup`, `migrate`, `send`, `logout`, `pause`, `resume`,
`cron`, `webhook`, `backup`, `import`, `pairing`, `cloud`, `vault`, or anything
under `auth` / `secrets` / `egress` without the user asking. Those mutate the
user's environment, dispatch external messages, or touch credentials.

## Troubleshooting

| Symptom | Cause |
|---|---|
| `argument -z/--oneshot: expected one argument` | the prompt did not immediately follow `-z` (e.g. `-z -t memory "…"`), or it was unquoted |
| Hangs forever | interactive mode (no `-z`), `sessions delete` without `-y`, or a tool-heavy query with no `timeout` |
| `HTTP 400 … model is not supported` on stdout, exit 0 | bad `-m`/`--provider` override; check the usage report |
| Answer ignores repo context | wrong CWD (use `--in <repo>` or `cd`), or `--ignore-rules` |
| Answer ignores known facts | `--ignore-rules` / `--safe-mode` dropped `MEMORY.md` system-prompt injection; or `-t` omitted `memory` so the `memory` search/write tool was unavailable |
| Answer has no memory of the previous run | expected — `-z` does not resume; restate the context |
| "Remembered" but nothing stored | grep the active profile's `MEMORY.md`; re-run with an explicit "save it to memory" instruction |
| Empty stdout, exit 0 | failed run — check `--usage-file` |
| Nonzero exit, no usage report | preflight failure — bad flag or invalid `-t` toolset name |

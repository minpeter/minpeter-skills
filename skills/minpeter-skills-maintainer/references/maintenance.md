# Maintenance runbook

## 0. Set up the /tmp clone

All work happens in a throwaway clone named after the skill being touched, never
in a long-lived local checkout:

```bash
SKILL=<kebab-name>
KIND=skill                     # skill = new | docs = edit | chore = rename/remove
BRANCH=$KIND/$SKILL            # removals: BRANCH=chore/remove-$SKILL
WORK=/tmp/minpeter-skills-$SKILL
rm -rf "$WORK"
git clone https://github.com/minpeter/minpeter-skills.git "$WORK"
cd "$WORK"
git switch -c "$BRANCH"
```

`KIND` drives the commit type used in §5; `BRANCH` is what you actually push, so
set it once here and never re-derive it later.

If `gh` is authenticated you can use `gh repo clone minpeter/minpeter-skills "$WORK"`
instead; the HTTPS URL works either way.

One clone per skill. If you are touching two skills, make two clones and two PRs
— the directory name is the lock that keeps them from colliding.

Run everything below from `$WORK`.

## 1. Enumerate what the CLI sees

```bash
npx skills add . --list
```

This parses every `SKILL.md` and prints `name` + `description`. If a skill is
missing from the output, or a name looks wrong, the frontmatter is broken or the
file is misplaced. This is the closest thing this repo has to a build.

## 2. Check the three-way sync

Normalize all three sources to bare skill names, then compare:

```bash
# names declared in frontmatter
rg -N --no-filename '^name:' skills/*/SKILL.md | sed 's/^name:[[:space:]]*//' | sort

# names referenced by the README index table
rg -o 'skills/([a-z0-9-]+)/SKILL\.md' -r '$1' README.md | sort -u

# names listed in the skills.sh groupings
jq -r '.groupings[].skills[]' skills.sh.json | sort
```

All three must print the same set. Use `jq` for the JSON — a bare
`rg -o '"[a-z0-9-]+"' skills.sh.json` also matches the object keys (`title`,
`description`, `skills`, `groupings`) and the `notGrouped` value, so the
comparison silently stops meaning anything.

Also verify each frontmatter `name` equals its directory name:

```bash
for d in skills/*/; do
  n=$(rg -N --no-filename '^name:' "$d/SKILL.md" | sed 's/^name:[[:space:]]*//')
  [ "$n" = "$(basename "$d")" ] || echo "MISMATCH: $d has name: $n"
done
```

## 3. Check links and orphans

`python3 -B scripts/verify.py .` validates all markdown link targets
(`references/*.md`, `scripts/*`, and `#anchor` links) and orphan files across
every skill. If you want a standalone quick check, match **markdown link
targets** (not prose mentions):

```bash
# markdown link targets from SKILL.md into references/ that don't exist
rg -o '\]\((references/[^)#]+\.md)(?:#[^)]+)?\)' -r '$1' skills/*/SKILL.md | while IFS=: read -r f link; do
  [ -f "$(dirname "$f")/$link" ] || echo "BROKEN: $f -> $link"
done

# reference files that nothing links to (literal fixed-string match)
for f in skills/*/references/*.md; do
  rg -F -q "references/$(basename "$f")" "$(dirname "$(dirname "$f")")/SKILL.md" || echo "ORPHAN: $f"
done
```

## 3b. Check description length

The spec caps `description` at 1024 characters and harnesses enforce it — `pi`
prints `[Skill conflicts] … description exceeds 1024 characters` on every start
for each offender. It still loads the skill, so this never fails loudly at author
time; it just nags the user forever. Run the check instead:

```bash
python3 - <<'EOF'
import re, sys, pathlib
bad = 0
for p in sorted(pathlib.Path('skills').glob('*/SKILL.md')):
    fm = p.read_text().split('---')[1]
    m = re.search(r'^description: >-\n((?:  .*\n)+)', fm, re.M)
    if not m:
        print(f"    ????  {p.parent.name}: description is not a '>-' block")
        bad = 1
        continue
    n = len(' '.join(l.strip() for l in m.group(1).strip().split('\n')))
    print(f"{n:5d}  {'OVER' if n > 1024 else 'ok':4}  {p.parent.name}")
    bad |= n > 1024
sys.exit(bad)
EOF
```

It measures the **folded** string, which is what the harness sees: a `>-` block
scalar joins its lines with single spaces, so line count and per-line width are
irrelevant. Target ≤ 950 to leave headroom for later edits.

## 4. Check size and hygiene

```bash
wc -l skills/*/SKILL.md skills/*/references/*   # SKILL.md under ~500 lines

# filename must be uppercase SKILL.md; -iname also catches case-insensitive FS
find skills -iname 'skill.md' ! -name 'SKILL.md'   # must print nothing
find skills -mindepth 3 -name SKILL.md             # must print nothing: flat layout only

# no machine-local paths, no pinned tool versions in prescriptive guidance.
# Exclude this skill (it documents both patterns) and dated evidence ledgers
# such as tool-schema-design/references/provider-matrix.md.
META="!**/minpeter-skills-maintainer/**"
rg -n -i --glob "$META" '/home/[A-Za-z0-9]|/Users/[A-Za-z0-9]|C:\\Users\\[A-Za-z0-9]' skills/
rg -n --glob "$META" --glob '!**/provider-matrix.md' '@[0-9]+\.[0-9]+\.[0-9]+' skills/

# repository verifier & all unit test suites (single source of truth)
python3 -B scripts/verify.py .
python3 -B -m unittest discover -s scripts
python3 -B -m unittest discover -s skills/tool-schema-design/scripts
```

`find ... ! -name` is used instead of `ls skills/*/skill.md` because the glob
exits non-zero when it matches nothing, which trips up `&&` chains, and it misses
the bad case entirely on a case-insensitive filesystem.

## 4b. Scan for secrets and personal data

The repo is public and history is permanent, so this runs before every commit
([SKILL.md §4](../SKILL.md) has the full rule and placeholder conventions).
`python3 -B scripts/verify.py .` enforces all patterns below across every
tracked file (reporting `path:line`, skipping only individual lines annotated
with `verify:allow-pattern`). For manual spot-checks:

```bash
# credential shapes — must print nothing
rg -n -i 'gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{22,}|sk-(?:proj-|ant-[A-Za-z0-9-]+-)?[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|xox[baprs]-[A-Za-z0-9-]+|npm_[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY|Bearer [A-Za-z0-9._-]{20,}' skills/

# real emails (example.com/.org are the allowed placeholders)
rg -n '[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}' skills/ | rg -v '@example\.(com|org)\b'

# machine-local paths, 4-octet private IPs, connection strings and internal hostnames
rg -n -i '/home/[A-Za-z0-9]|/Users/[A-Za-z0-9]|C:\\Users\\[A-Za-z0-9]' skills/
rg -n '\b(?:10\.[0-9]+\.[0-9]+\.[0-9]+|192\.168\.[0-9]+\.[0-9]+|172\.(?:1[6-9]|2[0-9]|3[01])\.[0-9]+\.[0-9]+)\b' skills/
rg -n -i '(postgres|mysql|mongodb|redis)://|\.(?:internal|corp|local)\b' skills/
```

Two details keep the scan accurate without blind spots:

- The path scan runs case-insensitively (`-i`) with one `[A-Za-z0-9]` class for
  all three bases, so a real path is caught however it was written —
  `/home/Alice`, `/users/admin`, `c:\users\bob` <!-- verify:allow-pattern -->
  (NTFS and APFS are case-insensitive, so lowercase variants show up in real
  transcripts). A documented placeholder still passes: `<` and `…` are not
  alphanumeric in any case, so `/home/<user>/…` and `C:\Users\…` do not trip it.
- Do **not** exclude whole maintainer files from secret scanning; `verify.py`
  scans them too and skips only individual pattern-example lines tagged with
  `verify:allow-pattern`.

A hit elsewhere is not automatically a leak — read it and decide — but it is always
worth a look before the commit lands.

If something secret already reached `main`: rotate it, tell the user, and do not
rewrite history on your own.

## 5. Commit, push, and open the PR

```bash
# Derive the commit subject from KIND (§0) so it cannot contradict the branch.
case $KIND in
  skill) SUBJECT="feat(skills): add $SKILL" ;;
  docs)  SUBJECT="docs($SKILL): <what changed>" ;;
  chore) SUBJECT="chore(skills): <rename|remove> $SKILL" ;;
esac

# Fill in the <…> placeholders, then let this guard abort before committing.
(
  case $SUBJECT in
    *"<"*) echo "refusing: unfilled placeholder in subject: $SUBJECT" >&2; exit 1 ;;
  esac
) && git add -A -- skills README.md skills.sh.json AGENTS.md scripts \
  && git commit -m "$SUBJECT" \
  && git push -u origin HEAD          # pushes the branch you are on, whatever it is named

gh pr create \
  --title "$SUBJECT" \
  --body "$(cat <<'EOF'
## Summary
<what the skill covers, and why it exists>

## Sync
- [x] README.md index row
- [x] skills.sh.json grouping

## Verified
- `npx skills add . --list` parses the skill
- name matches directory, all references/ links resolve, no orphans
- no secrets, real emails, private hosts, or machine-local paths
EOF
)"
```

Stage the specific paths rather than `git add .`. The `docs`/`chore` subjects carry
`<…>` placeholders; the guard above aborts rather than letting a literal
`docs(<name>): <what changed>` reach a commit or PR title. Keep the PR title under
~70 chars. `gh pr create --fill` is fine for small refinements where the commit
message already says everything. `git push -u origin HEAD` is deliberate: it pushes
whatever branch is checked out, so it cannot drift from the name created in §0 (a
removal on `chore/remove-<name>` would fail against a re-derived `$KIND/$SKILL`).

**Never** push to `main` and never `git commit` in the user's own checkout of
this repo.

## 6. Merge (the user's call)

Leave the PR open for the user to read. Merge only when they ask:

```bash
gh pr merge <n> --squash --delete-branch
```

## 7. Install the merged skill on this machine

A merged PR does not touch the local install. Global-scope layout:

```
~/.agents/skills/<name>/        # the actual installed copy
~/.agents/.skill-lock.json      # source repo + skillFolderHash per skill
~/.pi/agent/skills/<name>       # symlink -> ../../../.agents/skills/<name>
<other agent dirs>/<name>       # one entry per detected agent
```

The canonical copy is the one under `~/.agents/skills/`; verify against that.
How each agent directory points at it varies (symlink, or a copy with `--copy`,
and some agents' dirs chain through another agent's), so do not assume a
particular link shape per agent — ask `npx skills ls -g` instead.

Until you reinstall, every agent keeps reading the pre-merge copy.

```bash
# 1. refresh the local checkout
cd <path-to-local-checkout>
git switch main && git pull

# 2a. NEW skill — not in .skill-lock.json yet, so `update` cannot see it
npx skills add -g minpeter/minpeter-skills --skill "$SKILL" -a '*' -y

# 2b. EXISTING skill — already locked, update in place
npx skills update -g "$SKILL"

# 3. verify the machine has the merged content (read the installed files)
rg -n '^name:' "$HOME/.agents/skills/$SKILL/SKILL.md"
[ -d "$HOME/.agents/skills/$SKILL/references" ] && ls "$HOME/.agents/skills/$SKILL/references/"
diff -r "$HOME/.agents/skills/$SKILL" "skills/$SKILL" && echo "install matches main"

# 4. drop the scratch clone
rm -rf "$WORK"
```

`npx skills ls -g` is useful for a human eyeball over install paths, agents, and
source repo, but its output is ANSI-colored and meant for reading — assert
against the files, as above, rather than grepping it.

`update` iterates over what is already in `.skill-lock.json`. Running it for a
brand-new skill is a silent no-op that looks like success — use `add` for the
first install, `update` after that.

Flags worth knowing:

| Flag | Effect |
|---|---|
| `-g` | global scope (`~/.agents/skills`, all projects). Omit for project-local. |
| `-a '*'` | install to every detected agent. `-a pi,claude-code` to narrow. |
| `-y` | skip prompts (needed for non-interactive runs). |
| `--copy` | copy instead of symlinking into agent dirs. |

After a **rename**: install the new name, then
`npx skills remove -g <old-name>`. The old directory, symlinks, and lock entry
persist otherwise, and two copies of the same guidance means ambiguous
activation.

After a **removal**: `npx skills remove -g <name>`.

If the reinstall looks like it did nothing, check `skillFolderHash` for the skill
in `~/.agents/.skill-lock.json` — an unchanged hash after a successful pull means
the CLI fetched a ref that does not have the merge yet.

## Renaming a skill

Clone with `KIND=chore` (§0), then:

1. `git mv skills/<old> skills/<new>`
2. Update `name:` in the moved `SKILL.md`.
3. Update `README.md`: both the link target and the visible cell text.
4. Update `skills.sh.json`.
5. `rg -n '<old>' .` and fix every remaining hit (other skills may cross-link).
6. Re-run steps 1–4 of this runbook, then §5–§7.

Renaming breaks installs that pinned the old name via
`npx skills add minpeter/minpeter-skills --skill <old>`, so treat it as a
breaking change: say so in the PR body, not just the commit.

## Removing a skill

Clone with `KIND=chore` and `BRANCH=chore/remove-$SKILL` (§0), then:

1. `git rm -r skills/<name>`
2. Delete the README row.
3. Remove the name from `skills.sh.json`. If its grouping becomes empty, delete
   the grouping — the schema requires `minItems: 1` for both `groupings` and
   `groupings[].skills`, so an empty array makes the file invalid.
4. After the PR merges: `npx skills remove -g <name>` (§7).

## skills.sh.json shape

Validated against `https://skills.sh/schemas/skills.sh.schema.json`
(`additionalProperties: false`, so no stray keys):

```jsonc
{
  "$schema": "https://skills.sh/schemas/skills.sh.schema.json",
  "notGrouped": "bottom",          // "top" | "bottom" — where ungrouped skills land
  "groupings": [                    // 1..50 entries
    {
      "title": "TypeScript",        // required, 1..120 chars
      "description": "...",         // optional, <=500 chars
      "skills": ["typescript-package"]  // required, 1..500 names
    }
  ]
}
```

A skill absent from every grouping still appears on the repo page (placed per
`notGrouped`), but grouping it is the convention here.

## Verifying activation end to end

To sanity-check a skill the way a consumer gets it, **before** the PR merges:

```bash
# install the branch under review into a scratch project
mkdir -p /tmp/skill-check && cd /tmp/skill-check
npx skills add "$WORK" --skill "$SKILL" -a claude-code -y --copy
```

Then read the installed copy and confirm the relative `references/` links still
resolve from the install location. Clean up `/tmp/skill-check` afterwards.

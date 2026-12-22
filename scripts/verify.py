#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///

# ─── How to run ───
# 1. Run with Python 3.11+ (zero external dependencies):
#      python3 -B scripts/verify.py .
# 2. Or run via uv:
#      uv run scripts/verify.py .
# 3. In CI on a PR, also check branch diff whitespace:
#      python3 -B scripts/verify.py . --base origin/main
# ──────────────────

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ALLOWED_FRONTMATTER_KEYS = {
    "name",
    "description",
    "license",
    "metadata",
    "compatibility",
    "allowed-tools",
}
KEBAB_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
ALLOW_PATTERN_MARKER = "verify:allow-pattern"
FENCE_LINE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
MD_LINK_RE = re.compile(r"(?<!\!)\[[^\]]+\]\(([^)\n]+)\)")
PINNED_VERSION_RE = re.compile(r"@[0-9]+\.[0-9]+\.[0-9]+")

SECRET_PATTERNS = {
    "GitHub token": r"gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{22,}",
    "OpenAI/Anthropic-style secret": r"sk-(?:proj-|ant-[A-Za-z0-9-]+-)?[A-Za-z0-9_-]{20,}",
    "AWS access key": r"AKIA[0-9A-Z]{16}",
    "Google API key": r"AIza[0-9A-Za-z_-]{35}",
    "Slack token": r"xox[baprs]-[A-Za-z0-9-]+",
    "npm token": r"npm_[A-Za-z0-9]{20,}",
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY",
    "Bearer token": r"Bearer [A-Za-z0-9._-]{20,}",
    "machine path": r"(?i)(?:/home/[A-Za-z0-9]|/Users/[A-Za-z0-9]|C:\\Users\\[A-Za-z0-9])",
    "private hostname": r"(?i)\.(?:internal|corp|local)\b",
    "private IP": r"\b(?:10\.[0-9]+\.[0-9]+\.[0-9]+|192\.168\.[0-9]+\.[0-9]+|172\.(?:1[6-9]|2[0-9]|3[01])\.[0-9]+\.[0-9]+)\b",
    "connection string": r"(?i)(?:postgres|mysql|mongodb|redis)://",
}
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv"}


def fail(message: str) -> None:
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(1)


def display_path(path: Path, repo: Path) -> str:
    try:
        return str(path.relative_to(repo))
    except ValueError:
        return path.name


def verify_git_whitespace(repo: Path, base_ref: str | None = None) -> None:
    checks: list[tuple[str, ...]] = [
        ("diff", "--check"),
        ("diff", "--cached", "--check"),
    ]
    if base_ref:
        checks.append(("diff", "--check", f"{base_ref}...HEAD"))
    for args in checks:
        try:
            result = subprocess.run(
                ["git", "-C", str(repo), *args],
                text=True,
                capture_output=True,
                check=False,
                timeout=30,
            )
        except subprocess.TimeoutExpired:
            fail(f"git {' '.join(args)} timed out")
        if result.returncode:
            print(result.stdout, end="")
            print(result.stderr, end="", file=sys.stderr)
            fail(f"git {' '.join(args)} failed")


def check_fenced_blocks_and_strip(text: str, label: str) -> str:
    """Validate balanced Markdown code fences and return non-fenced text."""
    in_fence = False
    fence_char = ""
    fence_len = 0
    non_fenced_lines: list[str] = []
    for line in text.splitlines():
        match = FENCE_LINE_RE.match(line)
        if not in_fence:
            if match:
                marker = match.group(1)
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
            else:
                non_fenced_lines.append(line)
        else:
            if match:
                marker = match.group(1)
                trailing = match.group(2).strip()
                if marker[0] == fence_char and len(marker) >= fence_len and not trailing:
                    in_fence = False
                    fence_char = ""
                    fence_len = 0
    if in_fence:
        fail(f"unbalanced fenced code blocks in {label}")
    return "\n".join(non_fenced_lines)


def parse_markdown_links(non_fenced_text: str) -> list[str]:
    targets: list[str] = []
    for raw_target in MD_LINK_RE.findall(non_fenced_text):
        target = raw_target.strip()
        if not target:
            continue
        # Strip optional markdown link title: path "title"
        if " " in target and not target.startswith("<"):
            target = target.split(" ", 1)[0].strip()
        if target.startswith("<") and target.endswith(">"):
            target = target[1:-1].strip()
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        path_part = target.split("#", 1)[0].strip()
        if path_part:
            targets.append(path_part)
    return targets


def check_markdown_hygiene(path: Path, repo: Path) -> str:
    raw = path.read_text(encoding="utf-8")
    rel = display_path(path, repo)
    if not raw.endswith("\n"):
        fail(f"file must end with a newline: {rel}")
    for number, line in enumerate(raw.splitlines(), 1):
        if line.rstrip() != line:
            fail(f"trailing whitespace in {rel}:{number}")
    return raw


def verify_skills_sh_json(data: Any, skill_names: list[str]) -> None:
    if not isinstance(data, dict):
        fail("skills.sh.json must be a JSON object")
    extra_top = set(data.keys()) - {"$schema", "notGrouped", "groupings"}
    if extra_top:
        fail(f"skills.sh.json has unsupported top-level key(s): {sorted(extra_top)}")
    if "notGrouped" in data and data["notGrouped"] not in ("top", "bottom"):
        fail("skills.sh.json notGrouped must be 'top' or 'bottom'")
    groupings = data.get("groupings")
    if not isinstance(groupings, list) or not (1 <= len(groupings) <= 50):
        fail("skills.sh.json groupings must be a non-empty array of 1..50 entries")

    seen_counts: dict[str, int] = {}
    for index, grouping in enumerate(groupings):
        if not isinstance(grouping, dict):
            fail(f"skills.sh.json groupings[{index}] must be an object")
        extra = set(grouping.keys()) - {"title", "description", "skills"}
        if extra:
            fail(f"skills.sh.json groupings[{index}] has unsupported key(s): {sorted(extra)}")
        title = grouping.get("title")
        if not isinstance(title, str) or not (1 <= len(title) <= 120):
            fail(f"skills.sh.json groupings[{index}].title must be a 1..120 char string")
        if "description" in grouping:
            desc = grouping["description"]
            if not isinstance(desc, str) or len(desc) > 500:
                fail(f"skills.sh.json groupings[{index}].description must be a string <=500 chars")
        skills_list = grouping.get("skills")
        if not isinstance(skills_list, list) or not (1 <= len(skills_list) <= 500):
            fail(f"skills.sh.json groupings[{index}].skills must be a non-empty array of 1..500 names")
        for item in skills_list:
            if not isinstance(item, str) or not item:
                fail(f"skills.sh.json groupings[{index}].skills entries must be non-empty strings")
            seen_counts[item] = seen_counts.get(item, 0) + 1

    expected = set(skill_names)
    actual = set(seen_counts.keys())
    missing = sorted(expected - actual)
    unknown = sorted(actual - expected)
    duplicates = sorted(name for name, count in seen_counts.items() if count != 1)
    if missing:
        fail(f"skills.sh.json is missing skill(s): {missing}")
    if unknown:
        fail(f"skills.sh.json lists unknown skill(s): {unknown}")
    if duplicates:
        fail(f"skills.sh.json lists skill(s) more than once: {duplicates}")


def verify_skill(repo: Path, skill_dir: Path) -> tuple[str, int, int, int]:
    skill_path = skill_dir / "SKILL.md"
    if not skill_path.is_file():
        fail(f"missing required file: {display_path(skill_path, repo)}")

    # Enforce flat layout and uppercase SKILL.md inside each skill directory.
    for candidate in sorted(skill_dir.rglob("*")):
        if not candidate.is_file():
            continue
        if candidate.name.lower() == "skill.md":
            if candidate != skill_path:
                fail(
                    f"disallowed nested or non-uppercase SKILL.md: {display_path(candidate, repo)}"
                )

    text = check_markdown_hygiene(skill_path, repo)
    rel_skill = display_path(skill_path, repo)

    frontmatter_match = re.match(r"\A---\n(?P<frontmatter>.*?)\n---\n", text, re.S)
    if not frontmatter_match:
        fail(f"{rel_skill} must contain one YAML frontmatter block")
    frontmatter = frontmatter_match.group("frontmatter")
    top_level_keys = {
        line.split(":", 1)[0]
        for line in frontmatter.splitlines()
        if line and not line.startswith((" ", "\t"))
    }
    unsupported = sorted(top_level_keys - ALLOWED_FRONTMATTER_KEYS)
    if unsupported:
        fail(f"{rel_skill} frontmatter has unsupported top-level key(s): {unsupported}")

    name_match = re.search(r"^name:\s*(\S+)\s*$", frontmatter, re.M)
    if not name_match or name_match.group(1) != skill_dir.name:
        fail(f"{rel_skill} frontmatter name must equal the skill directory ({skill_dir.name})")

    # Append trailing newline so description: >- at the end of frontmatter never loses its last line.
    desc_match = re.search(r"^description: >-\n((?:  .*\n)+)", f"{frontmatter}\n", re.M)
    if not desc_match:
        fail(f"{rel_skill} description must use one folded YAML block scalar (>-)")
    description = " ".join(line.strip() for line in desc_match.group(1).splitlines())
    if len(description) > 1024:
        fail(f"{rel_skill} description is {len(description)} characters; maximum is 1024")
    if len(description) > 950:
        print(
            f"WARN: {rel_skill} description is {len(description)} chars (target <= 950)",
            file=sys.stderr,
        )

    line_count = len(text.splitlines())
    if line_count > 500:
        fail(f"{rel_skill} has {line_count} lines; exceeds 500-line house budget")

    non_fenced_skill = check_fenced_blocks_and_strip(text, rel_skill)
    skill_links = parse_markdown_links(non_fenced_skill)
    linked_refs: set[str] = set()
    repo_resolved = repo.resolve()
    for target in skill_links:
        resolved = (skill_dir / target).resolve()
        try:
            resolved.relative_to(repo_resolved)
        except ValueError:
            fail(f"link escapes repository in {rel_skill}: {target}")
        if not resolved.is_file():
            fail(f"broken relative link from {rel_skill}: {target}")
        if target.startswith("references/") and target.endswith(".md"):
            linked_refs.add(target)

    refs_dir = skill_dir / "references"
    if refs_dir.is_dir():
        actual_refs = {f"references/{p.name}" for p in sorted(refs_dir.glob("*.md"))}
        orphan_refs = sorted(actual_refs - linked_refs)
        if orphan_refs:
            fail(f"unlinked orphan reference file(s) in {skill_dir.name}: {orphan_refs}")

        for ref_path in sorted(refs_dir.glob("*.md")):
            ref_text = check_markdown_hygiene(ref_path, repo)
            rel_ref = display_path(ref_path, repo)
            non_fenced_ref = check_fenced_blocks_and_strip(ref_text, rel_ref)
            for target in parse_markdown_links(non_fenced_ref):
                resolved = (ref_path.parent / target).resolve()
                try:
                    resolved.relative_to(repo_resolved)
                except ValueError:
                    fail(f"link escapes repository in {rel_ref}: {target}")
                if not resolved.is_file():
                    fail(f"broken relative link in {rel_ref}: {target}")

    # Check pinned @x.y.z versions in prescriptive markdown (except dated evidence ledgers).
    for md_path in sorted(skill_dir.rglob("*.md")):
        if md_path.name == "provider-matrix.md":
            continue
        rel_md = display_path(md_path, repo)
        for line_no, line in enumerate(md_path.read_text(encoding="utf-8").splitlines(), 1):
            if ALLOW_PATTERN_MARKER in line:
                continue
            if PINNED_VERSION_RE.search(line):
                fail(f"pinned package version in {rel_md}:{line_no}")

    return skill_dir.name, len(description), line_count, len(linked_refs)


def verify_tool_schema_design(repo: Path, skill_dir: Path, readme_text: str) -> None:
    text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    required_refs = {
        "references/provider-matrix.md",
        "references/authoring.md",
        "references/deep-dive.md",
        "references/conformance.md",
        "references/mcp-hosts.md",
        "references/security.md",
    }
    non_fenced = check_fenced_blocks_and_strip(text, display_path(skill_dir / "SKILL.md", repo))
    linked_refs = {t for t in parse_markdown_links(non_fenced) if t.startswith("references/") and t.endswith(".md")}
    missing_links = sorted(required_refs - linked_refs)
    if missing_links:
        fail(f"SKILL.md does not link required references: {missing_links}")

    for phrase in ("Loss-aware design", "semantic source contracts", "conformance cases"):
        if phrase not in readme_text:
            fail(f"README row is missing expected concept: {phrase}")

    architecture = re.search(
        r"^Use four layers:\n(?P<section>.*?)(?=^```)", text, re.M | re.S
    )
    if not architecture:
        fail("SKILL.md must define the four-layer architecture")
    for anchor in (
        r"1\. \*\*Semantic source contract\*\*:",
        r"2\. \*\*Target profile\*\*:",
        r"3\. \*\*Wire schema compiler\*\*:",
        r"4\. \*\*Runtime validator\*\*:",
    ):
        if not re.search(anchor, architecture.group("section")):
            fail(f"required architecture layer missing: {anchor}")

    compiler = re.search(
        r"^## Compiler contract\n(?P<section>.*?)(?=^## |\Z)", text, re.M | re.S
    )
    if not compiler:
        fail("SKILL.md must define a compiler contract")
    compiler_section = compiler.group("section")
    if not re.search(
        r'type Fidelity = "exact"\s*\|\s*"reversible"\s*\|\s*"lossy"\s*\|\s*"unsupported"',
        compiler_section,
    ):
        fail("compiler contract must define all four fidelity values")
    if not re.search(r"\bdistinction_lost:\s*boolean\b", compiler_section):
        fail("compiler contract must define distinction_lost")

    invariants = re.search(
        r"^## Non-negotiable invariants\n(?P<section>.*?)(?=^## |\Z)",
        text,
        re.M | re.S,
    )
    if not invariants:
        fail("SKILL.md must define non-negotiable invariants")
    invariant_section = invariants.group("section")
    if not re.search(r"Gemini parametersJsonSchema", invariant_section):
        fail("invariants must separate Gemini parametersJsonSchema")
    if not re.search(r"genuine no-argument tool uses an empty object", invariant_section):
        fail("invariants must define no-argument tools")

    conformance_text = (skill_dir / "references" / "conformance.md").read_text(
        encoding="utf-8"
    )
    if not re.search(r"^### C01: no argument\n", conformance_text, re.M):
        fail("conformance.md must define C01 no-argument behavior")
    c05_match = re.search(
        r"^### C05: optional nullable\n(?P<section>.*?)(?=^##+ |\Z)",
        conformance_text,
        re.M | re.S,
    )
    if not c05_match:
        fail("conformance.md must contain the C05 optional nullable case")
    conformance_records = []
    for block in re.findall(r"```json\n(.*?)\n```", c05_match.group("section"), re.S):
        try:
            conformance_records.append(json.loads(block))
        except json.JSONDecodeError:
            continue
    collapse_records = [
        record
        for record in conformance_records
        if record.get("diagnostic_code") == "OPTIONAL_NULLABLE_STATE_COLLAPSE"
    ]
    if not any(
        record.get("distinction_lost") is True
        and record.get("wire_fidelity") == "lossy"
        and record.get("default_action") == "reject"
        for record in collapse_records
    ):
        fail("optional nullable conformance must encode a boolean loss and rejection")


def scan_public_secrets(repo: Path) -> None:
    excluded_files = {
        repo / "scripts" / "verify.py",
        repo / "scripts" / "test_verify.py",
    }
    compiled = {label: re.compile(pattern) for label, pattern in SECRET_PATTERNS.items()}

    for path in sorted(repo.rglob("*")):
        if not path.is_file() or path in excluded_files:
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        rel = display_path(path, repo)
        for line_no, line in enumerate(content.splitlines(), 1):
            if ALLOW_PATTERN_MARKER in line:
                continue
            for label, regex in compiled.items():
                if regex.search(line):
                    fail(f"possible {label} in public content at {rel}:{line_no}")
            for email in EMAIL_RE.findall(line):
                if not email.lower().endswith(("@example.com", "@example.org")):
                    fail(f"possible non-example email in public content at {rel}:{line_no}")


def parse_args(argv: list[str]) -> tuple[Path, str | None]:
    repo_arg: str | None = None
    base_ref: str | None = None
    index = 1
    while index < len(argv):
        arg = argv[index]
        if arg == "--base":
            if index + 1 >= len(argv):
                fail("usage: verify.py [repository] [--base <ref>]")
            base_ref = argv[index + 1]
            index += 2
        elif arg.startswith("-"):
            fail("usage: verify.py [repository] [--base <ref>]")
        elif repo_arg is None:
            repo_arg = arg
            index += 1
        else:
            fail("usage: verify.py [repository] [--base <ref>]")
    return Path(repo_arg if repo_arg is not None else ".").resolve(), base_ref


def main() -> None:
    repo, base_ref = parse_args(sys.argv)
    readme = repo / "README.md"
    agents = repo / "AGENTS.md"
    groupings = repo / "skills.sh.json"
    skills_root = repo / "skills"

    for path in (readme, agents, groupings):
        if not path.is_file():
            fail(f"missing required file: {display_path(path, repo)}")
    if not skills_root.is_dir():
        fail(f"missing required directory: {display_path(skills_root, repo)}")

    readme_text = check_markdown_hygiene(readme, repo)
    check_markdown_hygiene(agents, repo)

    skill_dirs: list[Path] = []
    for entry in sorted(skills_root.iterdir()):
        if entry.name in SKIP_DIRS:
            continue
        if not entry.is_dir():
            fail(f"unexpected file directly under skills/: {display_path(entry, repo)}")
        if not KEBAB_RE.match(entry.name):
            fail(f"skill directory name must be kebab-case: {display_path(entry, repo)}")
        skill_dirs.append(entry)

    if not skill_dirs:
        fail("no skills found under skills/")

    summaries: list[tuple[str, int, int, int]] = []
    for skill_dir in skill_dirs:
        summaries.append(verify_skill(repo, skill_dir))

    skill_names = [item[0] for item in summaries]

    # 3-way sync: frontmatter names == README table links == skills.sh.json groupings
    readme_matches = re.findall(r"\[`([a-z0-9-]+)`\]\(skills/([a-z0-9-]+)/SKILL\.md\)", readme_text)
    for label, target in readme_matches:
        if label != target:
            fail(f"README skill link label '{label}' does not match path '{target}'")
    readme_counts: dict[str, int] = {}
    for _, target in readme_matches:
        readme_counts[target] = readme_counts.get(target, 0) + 1
    expected_set = set(skill_names)
    readme_set = set(readme_counts.keys())
    if expected_set - readme_set:
        fail(f"README.md is missing skill row(s): {sorted(expected_set - readme_set)}")
    if readme_set - expected_set:
        fail(f"README.md lists unknown skill(s): {sorted(readme_set - expected_set)}")
    readme_dups = sorted(name for name, count in readme_counts.items() if count != 1)
    if readme_dups:
        fail(f"README.md lists skill(s) more than once: {readme_dups}")

    try:
        groupings_data = json.loads(groupings.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        fail(f"skills.sh.json is not valid JSON: {exc}")
    verify_skills_sh_json(groupings_data, skill_names)

    tsd_dir = skills_root / "tool-schema-design"
    if tsd_dir.is_dir():
        verify_tool_schema_design(repo, tsd_dir, readme_text)

    scan_public_secrets(repo)

    if (repo / ".git").exists():
        verify_git_whitespace(repo, base_ref=base_ref)

    print(f"OK: repository verification passed ({len(summaries)} skills)")
    for name, desc_len, lines, ref_count in summaries:
        print(f"  - {name}: desc={desc_len}/1024, lines={lines}/500, refs={ref_count}")


if __name__ == "__main__":
    main()

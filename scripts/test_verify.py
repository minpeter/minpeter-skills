#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///

# ─── How to run ───
# 1. Run from the repository root:
#      python3 -B -m unittest discover -s scripts -v
# 2. Or run directly:
#      uv run scripts/test_verify.py
# ──────────────────

from __future__ import annotations

import contextlib
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import verify


class VerifyScriptTests(unittest.TestCase):
    def copy_repository(self, destination: Path) -> None:
        source = Path(__file__).resolve().parents[1]
        shutil.copy2(source / "README.md", destination / "README.md")
        shutil.copy2(source / "LICENSE", destination / "LICENSE")
        shutil.copy2(source / "AGENTS.md", destination / "AGENTS.md")
        shutil.copy2(source / "skills.sh.json", destination / "skills.sh.json")
        shutil.copytree(
            source / "skills",
            destination / "skills",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )

    def run_verifier(self, repository: Path, *arguments: str) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with patch.object(sys, "argv", ["verify.py", str(repository), *arguments]):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                try:
                    verify.main()
                except SystemExit as error:
                    return int(error.code), stdout.getvalue(), stderr.getvalue()
        return 0, stdout.getvalue(), stderr.getvalue()

    def test_real_repository_passes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory)
            self.copy_repository(repository)
            code, stdout, stderr = self.run_verifier(repository)
        self.assertEqual((code, stderr), (0, ""))
        self.assertIn("repository verification passed (5 skills)", stdout)

    def test_rejects_extra_arguments(self) -> None:
        code, _, stderr = self.run_verifier(Path("."), "extra")
        self.assertEqual(code, 1)
        self.assertIn("usage: verify.py [repository]", stderr)

    def test_missing_path_error_is_repository_relative(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory) / "missing-repository"
            code, _, stderr = self.run_verifier(repository)
        self.assertEqual(code, 1)
        self.assertIn("README.md", stderr)
        self.assertNotIn(str(repository), stderr)

    def test_accepts_description_as_last_frontmatter_key_without_dropping_last_line(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory)
            self.copy_repository(repository)
            skill = repository / "skills" / "tool-schema-design" / "SKILL.md"
            original = skill.read_text(encoding="utf-8")
            frontmatter = original.split("---", 2)[1]
            # Put a single-line >- description as the VERY LAST key in frontmatter.
            reordered = (
                "\nname: tool-schema-design\n"
                "license: MIT\n"
                "metadata:\n"
                "  author: minpeter\n"
                "description: >-\n"
                "  " + ("a" * 1025) + "\n"
            )
            skill.write_text(original.replace(frontmatter, reordered), encoding="utf-8")
            code, _, stderr = self.run_verifier(repository)
        self.assertEqual(code, 1)
        self.assertIn("1025 characters; maximum is 1024", stderr)

    def test_accepts_optional_frontmatter_fields_in_different_order(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory)
            self.copy_repository(repository)
            skill = repository / "skills" / "tool-schema-design" / "SKILL.md"
            original = skill.read_text(encoding="utf-8")
            frontmatter = original.split("---", 2)[1]
            description = re.search(
                r"^description: >-\n((?:  .*\n)+)", f"{frontmatter}\n", re.M
            )
            self.assertIsNotNone(description)
            reordered = (
                "\nname: tool-schema-design\n"
                "license: MIT\n"
                "metadata:\n"
                "  author: minpeter\n"
                "description: >-\n"
                f"{description.group(1)}"
            )
            skill.write_text(original.replace(frontmatter, reordered), encoding="utf-8")
            code, stdout, stderr = self.run_verifier(repository)
        self.assertEqual((code, stderr), (0, ""))
        self.assertIn("repository verification passed", stdout)

    def test_rejects_readme_and_groupings_drift(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory)
            self.copy_repository(repository)
            other = repository / "skills" / "other-skill"
            other.mkdir()
            (other / "SKILL.md").write_text(
                "---\nname: other-skill\ndescription: >-\n  Valid test skill.\n---\n\n# Other\n",
                encoding="utf-8",
            )
            code, _, stderr = self.run_verifier(repository)
        self.assertEqual(code, 1)
        self.assertIn("README.md is missing skill row(s): ['other-skill']", stderr)

    def test_rejects_invalid_skills_sh_json_schema(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory)
            self.copy_repository(repository)
            groupings_path = repository / "skills.sh.json"
            data = json.loads(groupings_path.read_text(encoding="utf-8"))
            data["unexpectedKey"] = True
            groupings_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            code, _, stderr = self.run_verifier(repository)
        self.assertEqual(code, 1)
        self.assertIn("unsupported top-level key", stderr)

    def test_rejects_lowercase_and_nested_skill_md(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory)
            self.copy_repository(repository)
            nested = repository / "skills" / "capturing-ui-screenshots" / "sub" / "SKILL.md"
            nested.parent.mkdir()
            nested.write_text("# nested\n", encoding="utf-8")
            code, _, stderr = self.run_verifier(repository)
        self.assertEqual(code, 1)
        self.assertIn("disallowed nested or non-uppercase SKILL.md", stderr)

    def test_allows_anchor_links_and_validates_scripts_links(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory)
            self.copy_repository(repository)
            skill = repository / "skills" / "hermes-agent-consult" / "SKILL.md"
            text = skill.read_text(encoding="utf-8")
            text += "\nSee [mem](references/cli.md#memory-layout).\n"
            skill.write_text(text, encoding="utf-8")
            code, _, stderr = self.run_verifier(repository)
        self.assertEqual((code, stderr), (0, ""))

        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory)
            self.copy_repository(repository)
            skill = repository / "skills" / "tool-schema-design" / "SKILL.md"
            text = skill.read_text(encoding="utf-8")
            text += "\nSee [missing script](scripts/does_not_exist.py).\n"
            skill.write_text(text, encoding="utf-8")
            code, _, stderr = self.run_verifier(repository)
        self.assertEqual(code, 1)
        self.assertIn("broken relative link", stderr)

    def test_scans_modern_secret_tokens_and_reports_path_and_line(self) -> None:
        samples = [
            ("sk-proj-" + "A" * 24, "OpenAI/Anthropic-style secret"),
            ("sk-ant-api03-" + "A" * 24, "OpenAI/Anthropic-style secret"),
            ("github_pat_" + "A" * 24, "GitHub token"),
            ("AIza" + "A" * 35, "Google API key"),
            ("xoxb-1234567890-abcdef", "Slack token"),
            ("npm_" + "A" * 24, "npm token"),
        ]
        for token, expected_label in samples:
            with self.subTest(expected_label=expected_label):
                with tempfile.TemporaryDirectory() as directory:
                    repository = Path(directory)
                    self.copy_repository(repository)
                    target = repository / "skills" / "capturing-ui-screenshots" / "SKILL.md"
                    target.write_text(
                        f"{target.read_text(encoding='utf-8')}\nleaked {token}\n",
                        encoding="utf-8",
                    )
                    code, _, stderr = self.run_verifier(repository)
                self.assertEqual(code, 1)
                self.assertIn(expected_label, stderr)
                self.assertIn("skills/capturing-ui-screenshots/SKILL.md:", stderr)

    def test_scans_maintainer_skill_except_allowlisted_lines(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory)
            self.copy_repository(repository)
            maintainer = repository / "skills" / "minpeter-skills-maintainer" / "SKILL.md"
            maintainer.write_text(
                f"{maintainer.read_text(encoding='utf-8')}\nleaked dev@private.test\n",
                encoding="utf-8",
            )
            code, _, stderr = self.run_verifier(repository)
        self.assertEqual(code, 1)
        self.assertIn("non-example email", stderr)
        self.assertIn("skills/minpeter-skills-maintainer/SKILL.md:", stderr)

        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory)
            self.copy_repository(repository)
            maintainer = repository / "skills" / "minpeter-skills-maintainer" / "SKILL.md"
            maintainer.write_text(
                f"{maintainer.read_text(encoding='utf-8')}\nexample /home/Alice <!-- verify:allow-pattern -->\n",
                encoding="utf-8",
            )
            code, _, stderr = self.run_verifier(repository)
        self.assertEqual((code, stderr), (0, ""))

    def test_scans_top_level_public_files(self) -> None:
        for rel_name in ("AGENTS.md", "LICENSE"):
            with self.subTest(file=rel_name):
                with tempfile.TemporaryDirectory() as directory:
                    repository = Path(directory)
                    self.copy_repository(repository)
                    path = repository / rel_name
                    path.write_text(
                        f"{path.read_text(encoding='utf-8')}contact person@private.test\n",
                        encoding="utf-8",
                    )
                    code, _, stderr = self.run_verifier(repository)
                self.assertEqual(code, 1)
                self.assertIn("non-example email", stderr)
                self.assertIn(f"{rel_name}:", stderr)

    def test_rejects_pinned_version_outside_provider_matrix(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory)
            self.copy_repository(repository)
            target = repository / "skills" / "typescript-package" / "SKILL.md"
            target.write_text(
                f"{target.read_text(encoding='utf-8')}\nInstall tsdown@1.2.3.\n",
                encoding="utf-8",
            )
            code, _, stderr = self.run_verifier(repository)
        self.assertEqual(code, 1)
        self.assertIn("pinned package version", stderr)

    def test_rejects_string_loss_flag_in_c05(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory)
            self.copy_repository(repository)
            conformance = repository / "skills" / "tool-schema-design" / "references" / "conformance.md"
            text = conformance.read_text(encoding="utf-8")
            text = text.replace(
                '"wire_fidelity": "lossy",\n  "distinction_lost": true,',
                '"wire_fidelity": "lossy",\n  "distinction_lost": "true",',
                1,
            )
            text = text.replace(
                "### C06: nested closed objects",
                "### C06: nested closed objects\n\n```json\n"
                '{"wire_fidelity": "lossy", "distinction_lost": true, '
                '"diagnostic_code": "OPTIONAL_NULLABLE_STATE_COLLAPSE", '
                '"default_action": "reject"}\n```',
                1,
            )
            conformance.write_text(text, encoding="utf-8")
            code, _, stderr = self.run_verifier(repository)
        self.assertEqual(code, 1)
        self.assertIn("boolean loss and rejection", stderr)

    def test_git_whitespace_uses_fixed_argv_and_timeout(self) -> None:
        completed = type("Completed", (), {"returncode": 0, "stdout": "", "stderr": ""})()
        with patch("verify.subprocess.run", return_value=completed) as run:
            verify.verify_git_whitespace(Path("/repo"), base_ref="origin/main")
        self.assertEqual(run.call_count, 3)
        first_args, first_kwargs = run.call_args_list[0]
        self.assertEqual(first_args[0][:3], ["git", "-C", "/repo"])
        self.assertEqual(first_kwargs["timeout"], 30)
        self.assertFalse(first_kwargs["check"])
        third_args, _ = run.call_args_list[2]
        self.assertEqual(third_args[0][-1], "origin/main...HEAD")

    def test_rejects_orphan_reference_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory)
            self.copy_repository(repository)
            orphan = repository / "skills" / "hermes-agent-consult" / "references" / "orphan.md"
            orphan.write_text("# Orphan\n", encoding="utf-8")
            code, _, stderr = self.run_verifier(repository)
        self.assertEqual(code, 1)
        self.assertIn("unlinked orphan reference", stderr)

    def test_rejects_broken_relative_link_in_reference(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory)
            self.copy_repository(repository)
            ref = repository / "skills" / "tool-schema-design" / "references" / "security.md"
            ref.write_text(f"{ref.read_text(encoding='utf-8')}\nSee [missing](missing.md).\n", encoding="utf-8")
            code, _, stderr = self.run_verifier(repository)
        self.assertEqual(code, 1)
        self.assertIn("broken relative link", stderr)


if __name__ == "__main__":
    unittest.main()

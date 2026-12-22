# minpeter-skills

minpeter's collection of reusable [Agent Skills](https://agentskills.io) — the open
`SKILL.md` format (originated by Anthropic, adopted by Vercel's `npx skills`
ecosystem and 20+ coding agents).

## Install

Uses the [`skills`](https://github.com/vercel-labs/skills) CLI:

```bash
# add the whole collection (interactive)
npx skills add minpeter/minpeter-skills

# list what's inside first
npx skills add minpeter/minpeter-skills --list

# add one skill, non-interactively, into a specific agent
npx skills add minpeter/minpeter-skills --skill typescript-package -a claude-code -y

# install globally (all projects) instead of into ./<agent>/skills
npx skills add -g minpeter/minpeter-skills
```

You can also drop a skill folder straight into `.claude/skills/` (Claude Code),
`.codex/skills/`, `.cursor/`, etc. — the format is portable across agents.

## Skills

| Skill | What it does | When to use |
|-------|--------------|-------------|
| [`typescript-package`](skills/typescript-package/SKILL.md) | minpeter's house style for TS packages & monorepos: pnpm (latest) + Turborepo + Changesets + Biome-via-ultracite (zero ignores) + tsdown + Vitest, `tsc --noEmit` typecheck, the namespaced source-condition for zero-build internal deps, and mandatory npm OIDC trusted publishing. | Scaffolding a new TS library/monorepo, adding a workspace package, or reviewing `package.json` / `tsconfig` / `biome` / `turbo` / CI for consistency. |
| [`hermes-agent-consult`](skills/hermes-agent-consult/SKILL.md) | Consult the local `hermes` agent as the long-term-memory oracle before asking the user: `hermes -z "<query>"` for infra/history/decision context, `-t memory -z "Remember: …"` to teach back an infra change, and one-shot review of a diff or plan. Covers query construction, the exit-code-0 failure trap, and what never goes into a prompt. | A task needs context the repo doesn't contain, you changed infra worth remembering, or you want a second opinion from an agent with the operational history. |
| [`capturing-ui-screenshots`](skills/capturing-ui-screenshots/SKILL.md) | Reproducible Playwright evidence captures in Amp orbs (with portable local-preview fallbacks): E2E/mock-auth builds, supervised preview services, precise API mocks, serial portal overlay flows, visual verification, and cleanup. | A web-app change needs review screenshots or browser-state evidence, especially for animated overlays, detached locators, or an existing single-worker E2E flow. |
| [`tool-schema-design`](skills/tool-schema-design/SKILL.md) | Loss-aware design for LLM tool interfaces and schemas: semantic source contracts, versioned provider-surface targets, wire-schema compilers, authoring patterns, MCP hosting/catalog scaling, security hardening, conformance cases, and live multi-harness model evals. | Writing or reviewing MCP tools (`inputSchema`/`outputSchema`/`structuredContent`), OpenAI/Anthropic/Gemini/Vertex/Bedrock/DeepSeek/Cohere/xAI/Fireworks tool schemas, Standard Schema/Zod/Pydantic adapters, `defer_loading`/Code Mode/prompt caching, or live multi-harness tool evals. |
| [`minpeter-skills-maintainer`](skills/minpeter-skills-maintainer/SKILL.md) | How to maintain this repo: work from a `/tmp/minpeter-skills-<name>` clone (or fresh worktree) and open a PR, reinstall the skill locally after merge, scaffold with `npx skills init`, frontmatter + naming rules, progressive disclosure into `references/`, and keeping `SKILL.md` / `README.md` / `skills.sh.json` in sync. | Adding, editing, renaming, or removing a skill here, or fixing index/grouping drift. |

Each skill keeps `SKILL.md` short and links out to `references/` for the heavy
detail (copy-paste templates, deep-dives) — Vercel's recommended progressive-disclosure pattern.

## License

[MIT](LICENSE) © minpeter

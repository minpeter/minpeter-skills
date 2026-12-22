---
name: typescript-package
description: >-
  minpeter's house style for publishable TypeScript libraries and library
  monorepos: pnpm (latest), Turborepo, Changesets, Biome via ultracite with ZERO
  ignores/overrides, tsdown, Vitest + v8 coverage, `tsc --noEmit`, namespaced
  source-condition for zero-build internal deps, and npm OIDC trusted publishing
  (no CI `NPM_TOKEN`). Use when scaffolding a publishable TS library or library
  monorepo, adding a workspace package, or auditing `package.json`, `tsconfig`,
  `biome.jsonc`, `turbo.json`, or release CI against this style. Do not use for
  frontend/Next.js/Vite application repos or projects intentionally keeping an
  existing non-locked stack. Templates: references/templates.md. Source
  condition: references/source-condition.md. OIDC publishing:
  references/publishing-oidc.md.
license: MIT
metadata:
  author: minpeter
  verified_at: "2026-12-23"
---

# TypeScript package style (minpeter)

An opinionated, **locked** toolchain for TypeScript libraries and monorepos.
"Locked" means: don't re-litigate these per project — they are the defaults.
Every choice below was distilled from minpeter's own repos and then checked
against current ecosystem best practice (see the verdicts in `references/`).

## The locked stack

| Concern        | Choice (no substitutes)                                   |
|----------------|----------------------------------------------------------|
| Package manager| **pnpm latest**, with the resolved version recorded in `packageManager` |
| Monorepo       | pnpm workspaces + **Turborepo latest**                   |
| Lint + format  | **Biome latest** via **`ultracite` latest** — **zero ignores** (§3) |
| Type-check     | **`tsc --noEmit`** only — never emit JS with tsc          |
| Build          | **tsdown latest** — **not tsup**, not raw tsc             |
| Internal deps  | **namespaced source-condition** `@minpeter/source` (§5)  |
| Tests          | **Vitest latest** + v8 coverage                           |
| Versioning     | **Changesets**                                            |
| Publish        | **npm OIDC trusted publishing**, mandatory (§6)           |
| TS compiler    | **TypeScript latest stable**                              |
| Filenames      | **kebab-case** (enforced by ultracite)                    |

> If you find ESLint, Prettier, tsup, npm/yarn lockfiles, a long-lived
> `NPM_TOKEN`, or `// biome-ignore` comments → that's **not** this style. Flag it.

## 1. Decision: single package vs monorepo

```
One publishable thing  → SINGLE-PACKAGE repo (src/ at root). No turbo, no source-condition.
Several related pkgs    → MONOREPO (packages/*, turbo, source-condition for internal deps).
```

## 2. Scaffold checklist

1. `pnpm-workspace.yaml` with `packages: ["packages/*"]` (omit for single pkg);
   put pnpm settings (`onlyBuiltDependencies`, `verifyDepsBeforeRun`) here, not `.npmrc`.
2. Resolve the toolchain at scaffold time: install/pin `pnpm@latest` (via
   `corepack use pnpm@latest` on Node ≤24, or standalone `pnpm` on Node 25+
   where Corepack is no longer bundled), install all dev tools with `@latest`
   (including `@types/node` and `@vitest/coverage-v8`), then keep the resolved
   `packageManager`, dependency ranges, and lockfile that pnpm writes.
3. `tsconfig.base.json` (shared strict options) + root `tsconfig.json`
   (`noEmit`, `customConditions`) + `tsconfig.build.json` (NO custom condition)
   + per-package `packages/<pkg>/tsconfig.json` extending `../../tsconfig.json`.
4. `biome.jsonc` = **just** `extends: ["ultracite/biome/core", "ultracite/biome/vitest"]`. Nothing else (§3).
5. **tsdown** per package (`tsconfig: "../../tsconfig.build.json"` in monorepos);
   `tsc --noEmit` for typecheck.
6. Per-package `package.json`: `type: module`, `sideEffects: false`,
   `exports` with the source-condition (§5), `publishConfig: { "access": "public" }`
   (provenance is attached automatically on OIDC trusted publish; see §6).
7. `.changeset/config.json`, `turbo.json`, `vitest.config.ts`.
8. CI (`ci.yml`: lint → typecheck → test → build → **attw**) and
   `release.yml` (Changesets + **OIDC**, §6).

→ **All file contents are in [`references/templates.md`](references/templates.md).** Copy them verbatim.

## 3. Biome via ultracite — ZERO ignores (hard rule)

The whole `biome.jsonc` is two lines of intent:

```jsonc
{
  "$schema": "https://biomejs.dev/schemas/<installed-biome-version>/schema.json",
  "extends": ["ultracite/biome/core", "ultracite/biome/vitest"]
}
```

**No `files.includes` ignores. No `overrides`. No rule `"off"`. No
`// biome-ignore` / `// biome-ignore-all` comments.** ultracite is already very
strict and already relaxes the right things itself (tests, `*.config.ts`,
`*.d.ts`, generated/build dirs, `noConsole` off). Adding exceptions is how a
style guide rots — the rule here is **fix the code, not the config**.

Practical consequences (this is *why* zero-ignore works cleanly):
- **No barrel files.** ultracite's `noBarrelFile` fires on pure re-export
  barrels. Instead of overriding it (what older repos did), **expose subpath
  exports that point at real modules** (§5) — and if you keep a root `.`
  export, put actual API code in `src/index.ts` (a handful of re-exports in a
  tiny package is fine; a pure re-export barrel is not). This is also better for
  tree-shaking.
- **kebab-case filenames**, **`interface` over `type`**, **no `enum`** (const
  objects / unions), **no `any`**, **no `!`**, **`node:` import protocol**,
  **type-only `import type`/`export type`** — all enforced; just write to them.
- Worktree/scratch dirs (`.omx`, `.omo`) → put them in `.gitignore`; ultracite
  sets `vcs.useIgnoreFile: true`, so Biome skips them **without** a Biome ignore.

See [`references/templates.md`](references/templates.md) for the full list of what ultracite enforces.

## 4. Build with tsdown + `tsc --noEmit`

- **tsdown** (Rolldown/Oxc based — the modern successor to tsup) is the only
  build tool. `dts: true`, `sourcemap: true`, `unbundle: true` for
  file-per-module output (pairs well with subpath exports).
- **`tsc` never emits.** `"typecheck": "tsc --noEmit"`. The bundler owns output.
- Default to **ESM-only** (`"type": "module"`, exports use `import`). Ship CJS
  only if you actually have CJS consumers — and then nest `types` correctly per
  branch (`.d.ts` vs `.d.cts`); see the dual template.

## 5. Internal deps: the namespaced source-condition (monorepo only)

**Verdict: keep it.** It's the Colin McDonnell / TypeScript-endorsed way to get
zero-build "live types" across a monorepo, and unlike `publishConfig.exports` it's
package-manager-agnostic. But it has sharp edges — wire **all four** of these or it
silently resolves to stale `dist`:

```jsonc
// each publishable package's package.json — condition FIRST, then types, then import
"exports": {
  "./package.json": "./package.json",
  ".": {
    "@minpeter/source": "./src/index.ts",
    "types": "./dist/index.d.ts",
    "import": "./dist/index.js"
  }
}
```
1. **Root `tsconfig.json`**: `"customConditions": ["@minpeter/source"]` (editor + `tsc --noEmit` resolve to source).
2. **Build config** (`tsconfig.build.json`, wired explicitly via
   `tsconfig: "../../tsconfig.build.json"` in `tsdown.config.ts`): **must NOT**
   carry the condition, or your `.d.ts` resolves sibling deps to `.ts`.
3. **tsx**: `tsx --conditions=@minpeter/source` (tsx does **not** read tsconfig
   — it'll silently miss otherwise).
4. **Vitest**: `resolve: { conditions: ["@minpeter/source"] }`.

**Guardrails (non-negotiable):**
- Namespace the condition (`@minpeter/source`, never bare `source`) so it can't collide.
- TypeScript does **not** error if the `src` file is missing — it silently falls
  back. So run **`attw --pack`** (`@arethetypeswrong/cli`) in CI on every
  publishable package to prove external consumers get correct `dist` types.

Full rationale, the contested history, every footgun, and citations:
**[`references/source-condition.md`](references/source-condition.md).** (Single-package repos: skip all of this.)

## 6. Publish: npm OIDC trusted publishing (mandatory)

**No `NPM_TOKEN` in CI. Ever.** CI releases authenticate via GitHub OIDC and
npm attaches provenance automatically.

- Release job needs `permissions: { contents: write, pull-requests: write, id-token: write }`
  for `changesets/action` (or `{ contents: read, id-token: write }` for a
  publish-only job that does not open PRs or push tags), a Node runtime
  supported by npm's trusted-publishing docs, and `npm@latest` installed
  immediately before publishing.
- **Repo-level gate:** Settings → Actions → General → Workflow permissions →
  keep default permissions **read-only**, and enable **"Allow GitHub Actions to
  create and approve pull requests"**. New repos default to PR creation off;
  without this, the CI run that opens the Version Packages PR fails with 403
  even when the workflow declares `pull-requests: write`.
- `changeset publish` works under OIDC; do **not** set `NODE_AUTH_TOKEN` on the
  publish step (npm only uses OIDC when the auth token env is unset).
- `publishConfig: { "access": "public" }` per package (provenance is automatic
  under trusted publishing; if you also set `"provenance": true`, pass
  `--provenance=false` on the one-time local bootstrap below).
- **One-time setup (human maintainer):** OIDC can't publish a package's *first
  ever* version, so the human maintainer runs a one-time local bootstrap publish
  from their own terminal (`npm publish --access public --provenance=false`) and
  connects the package's *Trusted Publisher* on npmjs.com (org/user + repo +
  workflow filename). Never handle npm credentials in an agent session or store
  an `NPM_TOKEN` in GitHub Secrets.

Step-by-step + the release workflow: **[`references/publishing-oidc.md`](references/publishing-oidc.md).**

## 7. Review checklist (use when auditing an existing repo)

- [ ] pnpm resolved from latest and recorded in `packageManager`; `pnpm-workspace.yaml` holds pnpm settings
- [ ] `biome.jsonc` extends ultracite and has **zero** overrides/ignores/`biome-ignore`
- [ ] No pure re-export barrel files; public API via subpath exports (and `main`/`types` dropped if root `.` is omitted)
- [ ] Build is **tsdown** (pointing explicitly at `tsconfig.build.json` in monorepos); `tsc` is `--noEmit` only
- [ ] (monorepo) source-condition wired in all 4 places; per-package `tsconfig.json` present; build tsconfig has none; `attw` in CI
- [ ] `exports` order: custom condition → `types` → `import`/`require` (types nested per branch if dual)
- [ ] `type: module`, `sideEffects: false`, `files: ["dist"]` (npm auto-includes `README.md`), `publishConfig.access: "public"`
- [ ] Release uses **OIDC** (`id-token: write`), no `NPM_TOKEN` in CI, supported Node runtime, and `npm@latest`
- [ ] kebab-case filenames; `interface` over `type`; no `enum`/`any`/`!`; `node:` imports
- [ ] Vitest + `@vitest/coverage-v8` + `@types/node`; Changesets configured

## NOT this style (flag in review)

ESLint / Prettier · tsup or raw-`tsc` library builds · npm/yarn/bun lockfiles ·
`NPM_TOKEN` secret for publishing · `// biome-ignore` or biome `overrides` ·
barrel `index.ts` re-export files · default-export-heavy modules ·
PascalCase/snake_case filenames · `enum` · `any` · non-null `!`.

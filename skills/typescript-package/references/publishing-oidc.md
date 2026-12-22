# Publishing: npm OIDC trusted publishing

**Mandatory. No `NPM_TOKEN` anywhere.** Releases authenticate via GitHub OIDC and
npm attaches provenance automatically.

## Requirements

| Thing            | Value                                                          |
|------------------|---------------------------------------------------------------|
| Node (release)   | Use the current Node runtime recommended by npm's trusted-publishing docs |
| npm CLI          | Install **`npm@latest`** immediately before publishing        |
| GH permissions   | `id-token: write` (+ `contents: read`; `write` only if pushing tags/PRs) |
| `NPM_TOKEN`      | **not needed** — and must be **absent** on the publish step   |
| Provenance       | automatic on trusted publish — **don't** pass `--provenance`  |

Resolve current GitHub Action major tags before copying the workflow
(`actions/checkout`, `actions/setup-node`, `pnpm/action-setup`,
`changesets/action`). Keep the workflow version-free in this guide so it does
not age into stale action tags.

## First release (manual maintainer bootstrap for a brand-new package)

OIDC **cannot create a package's first-ever version** (npm/cli #8544) — the
trusted publisher can only be configured on a package that already exists. The
**human maintainer** runs the one-time initial publish manually in their own
interactive terminal (never ask an agent to authenticate, read credentials, or
handle npm tokens); everything after is automated CI/OIDC.

```bash
# 1. build the package
pnpm --filter <pkg> build

# 2. human maintainer runs the initial publish from their own authenticated
#    terminal (scoped packages MUST pass --access public; pass
#    --provenance=false if publishConfig.provenance is true because local
#    publish cannot generate OIDC provenance and otherwise fails with EUSAGE).
cd packages/<pkg> && npm publish --access public --provenance=false
```

Now the package exists on npm → do the **trusted-publisher setup** below **once** →
from then on, all releases go through CI with OIDC + provenance and **no token**.
Re-check npm's trusted-publishing docs for net-new packages; if npm adds
first-publish support later, follow the current docs instead of this bootstrap.

## Trusted-publisher setup on npmjs.com (one-time, per package)

1. npmjs.com → the package page → **Settings** (admin/owner required for scoped/org
   packages).
2. **Trusted Publisher** section → **Connect** → choose **GitHub Actions**.
3. Fill: **Organization or user** = GitHub owner (e.g. `minpeter`); **Repository** =
   repo name only (e.g. `ai-router`); **Workflow filename** = file name only incl.
   extension, e.g. `release.yml` (it's assumed to be under `.github/workflows/`);
   **Environment** = only if your job sets `environment:` — must match exactly.
4. **Allowed actions** (shown for configs created after 2026-05-20): select at least
   `npm publish`. Save.
5. Verify after the first OIDC run: the version page shows a *Published via trusted
   publisher* / provenance badge linking the GitHub Actions run.

## .github/workflows/release.yml

```yaml
name: Release
on:
  push: { branches: [main] }
concurrency: ${{ github.workflow }}-${{ github.ref }}
permissions:
  contents: write          # changesets opens the version PR / pushes tags
  pull-requests: write
  id-token: write          # OIDC token for npm trusted publishing — REQUIRED
jobs:
  release:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@<current-major>
        with: { fetch-depth: 0 }
      - uses: pnpm/action-setup@<current-major>
      - uses: actions/setup-node@<current-major>
        with:
          node-version: lts/*              # LTS runtime + npm@latest below for OIDC trusted publishing
          check-latest: true
          cache: pnpm
          registry-url: https://registry.npmjs.org
      - run: npm install -g npm@latest      # keep trusted-publishing support current
      - run: pnpm install --frozen-lockfile
      - uses: changesets/action@<current-major>
        with:
          version: pnpm run version         # changeset version
          publish: pnpm run release         # turbo run build && changeset publish
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
          # NO NPM_TOKEN / NODE_AUTH_TOKEN — npm only uses OIDC when the auth env is unset
```

## Gotchas

- **Repo-level gate (easy to miss):** the workflow-level `pull-requests: write`
  permission is necessary but **not sufficient**. The repo (or org) must also have
  **Settings → Actions → General → Workflow permissions → "Allow GitHub Actions to
  create and approve pull requests"** enabled. New repos default to *read* with PR
  creation **off**, so the first CI run that tries to open a Version Packages PR
  fails with `403: GitHub Actions is not permitted to create or approve pull
  requests`. Fix: ask the repo admin to keep default workflow permissions
  **read-only** and enable the PR-creation checkbox in repository Settings,
  then re-run the failed workflow. Do **not** set default workflow permissions
  to *read and write*, which grants write permissions to every workflow in the
  repo that omits an explicit `permissions:` block.
- **Do not** set `NODE_AUTH_TOKEN` / `NPM_TOKEN` on the publish step — npm falls
  back to token auth if it's present and OIDC won't engage. (A read-only token for
  an earlier private-dep `pnpm install` is fine, just not on publish.)
- `changeset publish` calls `npm publish` under the hood, so OIDC + provenance flow
  through automatically.
- Keep the `npm install -g npm@latest` line even when the selected Node runtime
  currently bundles a compatible npm; it prevents this skill from freezing an
  old trusted-publishing minimum.
- Per-package `publishConfig: { "access": "public" }` (trusted publishing
  attaches provenance automatically; omit `"provenance": true` or pass
  `--provenance=false` during the one-time local bootstrap).

## Sources

- npm Docs — Trusted publishing: https://docs.npmjs.com/trusted-publishers/
- GitHub Changelog — npm trusted publishing GA: https://github.blog/changelog/2025-07-31-npm-trusted-publishing-with-oidc-is-generally-available/
- npm/cli #8544 — initial version can't use OIDC: https://github.com/npm/cli/issues/8544
- Phil Nash — npm trusted publishing gotchas (Jan 2026): https://philna.sh/blog/2026/01/28/trusted-publishing-npm/

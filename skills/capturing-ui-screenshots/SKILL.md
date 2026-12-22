---
name: capturing-ui-screenshots
description: >-
  Captures reproducible Playwright evidence screenshots and browser states from
  web apps in Amp orbs (with portable local-preview fallbacks in §2/§6) using
  mock auth, mocked APIs, supervised previews, and visual verification. Use when
  a UI change needs review PNGs, browser-state evidence, or reliable portal
  overlay captures (Radix Select, AlertDialog, Headless UI) where locators
  detach, overlays animate, or captures must run in a single-worker E2E flow.
  Do not use for headless API-only checks or static component snapshot tests
  that do not need a live browser.
license: MIT
compatibility: >-
  Primary flow targets Amp orbs (`amp orb service`, `view_media`,
  `.amp/in/artifacts/`); see §2 and §6 for portable local-preview equivalents.
metadata:
  author: minpeter
  verified_at: "2026-12-23"
---

# Capturing UI screenshots

Produce reviewable PNG evidence from a deterministic local app state. Build,
serve, check, and capture sequentially; mock every external dependency; inspect
the images; then remove capture-only code and stop the service.

## The invariant

- Use `--portal` only when a human needs a live preview URL. Playwright runs
  inside the orb and must use the service's private loopback URL from
  `amp orb service status`.
- Navigate only after installing mock auth and API routes (including a catch-all
  external-origin abort so unmocked calls cannot hit real backends).
- Capture viewport screenshots. Do not use `fullPage`: changing page dimensions
  can alter layout and stale overlay positioning.
- Every assertion waits for a specific state: visible, enabled, exact text, or
  final opacity. Prefer `reducedMotion: "reduce"` and
  `screenshot({ animations: "disabled" })`; use a roughly 500 ms settle only
  after explicit state waits for overlays that still animate paint.
- Run the build, service checks, Playwright work, and cleanup sequentially. Never
  launch parallel captures.

## 1. Build deterministic E2E state

Read the repository's own scripts and E2E setup first. Use its existing E2E-mode
build and mock-auth contract rather than inventing production credentials. Run
the build by itself and wait for success before starting the preview, for
example:

```bash
pnpm build --mode e2e
```

Adapt the command to the repository. The requirements are an optimized preview
build, E2E/mock-auth mode enabled at build time when the app requires it (verify
no production credentials or live endpoints are baked into `--mode e2e`), and no
concurrent build, server, test, or capture jobs.

If Chromium is missing for the installed Playwright revision, install exactly
that revision through the project's package manager before capturing:

```bash
pnpm exec playwright install chromium
```

Do not use bare `npx playwright` or pin a separate Playwright version — `npx`
can pull a different Playwright release than the project's lockfile.

## 2. Start and prove the supervised preview

Start a supervised orb service that consumes Amp's assigned `$PORT`. Keep the
variable expansion inside the service command, and omit `--portal` unless a
human explicitly needs to inspect the live E2E mock-auth preview:

```bash
amp orb service start ui-capture --command 'pnpm preview --host 127.0.0.1 --port "$PORT" --strictPort'
amp orb service status ui-capture
amp orb service logs ui-capture
```

If human live review is requested, add `--portal` and bind `--host 0.0.0.0`.
Outside Amp orbs, start `pnpm preview --host 127.0.0.1 --port <port> --strictPort`
as a background process, record its PID, and kill it in cleanup (§6).

Use the repository's package manager and preview script. Read the assigned port
from service status, then require an HTTP 200 over loopback before Playwright
starts:

```bash
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:<assigned-port>/
```

The result must be `200`. Diagnose status and logs before retrying. Share a
portal URL with a human reviewer only when explicitly enabled, and never make
internal Playwright traverse the portal proxy.

## 3. Write one disposable Playwright capture

Prefer a one-shot ESM script (`.mjs`, since top-level `await` requires ESM)
over a new test suite. Place it in a gitignored path **inside the repository
checkout** (e.g., `<repo>/.amp/in/capture.mjs`) — not `/tmp`, because Node
resolves `import "playwright"` relative to the script path rather than CWD.
Delete the script after capture. Keep screenshots under `.amp/in/artifacts/`
(or another gitignored scratch directory outside Amp orbs).

Mock authentication before the first navigation with `page.addInitScript`
(guarded by origin so `about:blank` or sandboxed iframes do not throw
`SecurityError`). Register a catch-all external-origin abort route **first**,
then register specific `route.fulfill` mocks (Playwright evaluates routes in
reverse registration order, so later specific routes override the catch-all). An
auth route must match only `/auth/me`, not invites or another auth subroute. Use
reserved `example.com` names in reusable examples:

```js
import { chromium } from "playwright";

const baseURL = process.env.CAPTURE_BASE_URL;
if (!baseURL) throw new Error("CAPTURE_BASE_URL is required");
const expectedOrigin = new URL(baseURL).origin;

const browser = await chromium.launch();
try {
  const context = await browser.newContext({
    viewport: { width: 1440, height: 1000 },
    reducedMotion: "reduce",
  });
  const page = await context.newPage();

  await page.addInitScript((origin) => {
    if (window.location.origin !== origin) return;
    localStorage.setItem(
      "example-auth",
      JSON.stringify({ user: { id: "example-user", email: "you@example.com" } }),
    );
  }, expectedOrigin);

  // Block any unmocked external origin so captures never leak to live backends.
  await page.route(
    /^https?:\/\/(?!127\.0\.0\.1(?::\d+)?\/|localhost(?::\d+)?\/)/,
    (route) => route.abort(),
  );

  await page.route(
    /^https:\/\/api\.example\.com\/auth\/me(?:\?.*)?$/,
    (route) => route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ id: "example-user", email: "you@example.com" }),
    }),
  );
  await page.route(
    /^https:\/\/api\.example\.com\/settings\/options(?:\?.*)?$/,
    (route) => route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ options: ["Default", "Final option"] }),
    }),
  );

  // Add the app-specific capture sequence from §4 here.
} finally {
  await browser.close();
}
```

Run the disposable script against the loopback preview URL:

```bash
CAPTURE_BASE_URL=http://127.0.0.1:<assigned-port> node .amp/in/capture.mjs
```

Adapt storage keys, response shapes, and endpoint origins to the app. Keep route
regexes anchored and specific. A broad pattern such as `**/auth/**` can swallow
invite subroutes and create misleading UI state.

If captures run inside an existing Playwright suite, preserve serial execution:

```ts
import { defineConfig } from "@playwright/test";

export default defineConfig({
  fullyParallel: false,
  workers: 1,
});
```

Also pass `--workers=1` when the command permits it. Do not add retries to hide
unstable state.

## 4. Capture portal overlays (Select, AlertDialog) reliably

Use a helper whose first act is a fresh navigation. The stable sequence is:

1. `page.goto()` the target route and wait for its final app-ready element.
2. Locate the combobox by role and accessible name, scroll it into view, wait
   for it to be both visible **and** enabled (auto-retrying — never a one-shot
   `isEnabled()` snapshot), then click it.
3. Wait for the target option by role and exact name to be visible, and if the
   overlay transitions opacity, wait for computed `opacity === "1"` (or pass
   `animations: "disabled"` to `page.screenshot`).
4. Take a viewport screenshot of the open dropdown (add a short ~500 ms settle
   only if paint still lags after opacity/state waits).
5. Fresh-navigate to the route again. Re-find every locator; never reuse an
   element handle or locator state from before navigation.
6. Reopen the Select, wait for the exact option, and click it (no settle needed
   when clicking straight through).
7. Click `Apply`, wait for the AlertDialog and its exact warning text to be
   visible, then capture the viewport dialog screenshot.

An adaptable helper looks like this:

```js
async function openTargetOption(page, { settle = false } = {}) {
  await page.goto(`${baseURL}/settings`, { waitUntil: "domcontentloaded" });
  await page.getByRole("heading", { name: "Example settings", exact: true })
    .waitFor({ state: "visible" });

  const trigger = page.getByRole("combobox", { name: "Example option" });
  await trigger.scrollIntoViewIfNeeded();
  await trigger.and(page.locator(":enabled")).waitFor({ state: "visible" });
  await trigger.click();

  const option = page.getByRole("option", { name: "Final option", exact: true });
  await option.waitFor({ state: "visible" });
  if (settle) {
    await page.waitForTimeout(500); // Only if portal paint still settles after reducedMotion.
  }
  return option;
}

await openTargetOption(page, { settle: true });
await page.screenshot({
  path: ".amp/in/artifacts/select-open.png",
  animations: "disabled",
});

const option = await openTargetOption(page); // Fresh page state and fresh locators.
await option.click();
await page.getByRole("button", { name: "Apply", exact: true }).click();
const dialog = page.getByRole("alertdialog");
await dialog.waitFor({ state: "visible" });
await dialog.getByText("This change affects current sessions.", { exact: true })
  .waitFor({ state: "visible" });
await page.screenshot({
  path: ".amp/in/artifacts/confirm-dialog.png",
  animations: "disabled",
});
```

Do not keep retrying a detached portal locator. Detachment means the browsing
context or overlay was replaced; repeating the same click indefinitely cannot
repair it.

## 5. Use fallbacks in this order

1. **Fresh page and reopen:** navigate again, reacquire locators, reopen the
   Select, and continue from known state.
2. **Existing passing E2E flow:** inject screenshot calls into an already-passing
   single-worker E2E test rather than rebuilding its setup.
3. **Focused keyboard navigation:** focus the Select trigger, use Arrow keys and
   Enter, and still wait for the exact option/dialog state.
4. **Reduced motion plus final state:** emulate reduced motion, then wait for the
   final overlay to be visible and opaque before a narrowly justified settle.

If those fail, stop and inspect the app state, service logs, route specificity,
and screenshot. Do not respond with unbounded locator retries or parallel workers.

## 6. Verify and clean up

1. Use `view_media` (or your harness's image viewer outside Amp orbs) on every
   PNG. Verify the intended overlay is open, labels are legible, no
   loading/error state is present, and no sensitive data appears.
2. If an image is wrong, change the state preparation or wait and recapture
   sequentially; do not crop away evidence of a bad state.
3. Delete the disposable capture script and any Playwright reports, traces,
   videos, or test-output directories. Keep requested review PNGs only under
   `.amp/in/artifacts/` and never stage them in a product commit.
4. Inspect `git status` and ensure capture scripts, reports, browser artifacts,
   and screenshots are absent from the product diff.
5. Close the browser in `finally`, then stop the supervised service:

```bash
amp orb service stop ui-capture
```

Check service status after stopping it. Cleanup is mandatory: abandoned browsers,
preview servers, workers, and retries consume orb resources and can make later
work unreliable.

## Review checklist

- [ ] E2E/mock-auth build completed before service startup.
- [ ] Supervised preview consumed `$PORT`; status, logs, and HTTP 200 checked.
- [ ] Internal Playwright used loopback; portal reserved for human review.
- [ ] Mock auth installed before navigation; API routes anchored and specific.
- [ ] Captures ran sequentially with one worker and explicit state waits.
- [ ] Select capture used fresh navigation, scroll, open, exact option, settle.
- [ ] Dialog capture fresh-navigated/reopened before select, Apply, exact warning.
- [ ] PNGs are viewport captures under `.amp/in/artifacts/` and were inspected.
- [ ] Temporary code and reports removed; browser and service stopped.

## NOT this style (flag it)

`fullPage: true` screenshots · `npx playwright install` pulling an unpinned
version · placing the `.mjs` capture script in `/tmp` where `import "playwright"`
cannot resolve · unguarded `localStorage.setItem` in `addInitScript` · missing
catch-all external-origin abort route · `--portal` enabled when no human live
review was requested · one-shot `isEnabled()` checks without waiting · unbounded
locator retries on detached portals · parallel workers (`--workers > 1`) ·
leaving capture scripts, screenshots, or preview services behind.

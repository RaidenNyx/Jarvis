import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

const baseUrl = (process.argv[2] || "http://127.0.0.1:8765").replace(/\/$/, "");
const captureDir = process.env.CAPTURE_DIR || "";

async function assertNoHeaderOrDockOverflow(page, label) {
  const report = await page.evaluate(() => {
    const vw = document.documentElement.clientWidth;
    const sw = document.documentElement.scrollWidth;
    const header = document.querySelector(".hud-topbar");
    const hRect = header ? header.getBoundingClientRect() : { left: 0, right: vw, top: 0, bottom: 60 };
    const topBtns = Array.from(document.querySelectorAll(".hud-topbar nav button, .hud-topbar nav a"))
      .filter((el) => el.offsetParent !== null && getComputedStyle(el).visibility !== "hidden")
      .map((el) => {
        const r = el.getBoundingClientRect();
        return { id: el.id || el.className, left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width };
      });
    const clipped = [];
    for (const b of topBtns) {
      if (b.left < -0.5 || b.right > vw + 0.5 || b.top < -0.5 || b.bottom > hRect.bottom + 2) {
        clipped.push({ ...b, vw, hBottom: hRect.bottom });
      }
    }
    const overlaps = [];
    for (let i = 0; i < topBtns.length; i++) {
      for (let j = i + 1; j < topBtns.length; j++) {
        const a = topBtns[i];
        const b = topBtns[j];
        const ix = Math.min(a.right, b.right) - Math.max(a.left, b.left);
        const iy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (ix > 1 && iy > 1) overlaps.push({ a: a.id, b: b.id, ix, iy });
      }
    }
    const dockBtns = Array.from(document.querySelectorAll(".voice-dock button, .command-capsule"))
      .filter((el) => el.offsetParent !== null)
      .map((el) => {
        const r = el.getBoundingClientRect();
        return { id: el.id || el.className, left: r.left, right: r.right };
      });
    const dockClipped = dockBtns.filter((b) => b.left < -0.5 || b.right > vw + 0.5);
    return { vw, sw, clipped, overlaps, dockClipped, count: topBtns.length };
  });

  assert.ok(report.sw <= report.vw + 2, `[${label}] Horizontal overflow: scrollWidth=${report.sw} > clientWidth=${report.vw}`);
  assert.equal(report.clipped.length, 0, `[${label}] Clipped topbar buttons: ${JSON.stringify(report.clipped)}`);
  assert.equal(report.overlaps.length, 0, `[${label}] Overlapping topbar buttons: ${JSON.stringify(report.overlaps)}`);
  assert.equal(report.dockClipped.length, 0, `[${label}] Clipped dock/composer controls: ${JSON.stringify(report.dockClipped)}`);
}

async function main() {
  if (captureDir) fs.mkdirSync(captureDir, { recursive: true });
  const browser = await chromium.launch({ headless: true });
  try {
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const page = await context.newPage();

    const pageErrors = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    const resp = await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
    assert.ok(resp && resp.status() === 200, `Expected 200 on /, got ${resp?.status()}`);

    const headers = resp.headers();
    assert.ok(headers["content-security-policy"]?.includes("script-src 'self'"), "Missing strict CSP script-src");
    assert.ok(!headers["content-security-policy"].match(/script-src[^;]*'unsafe-inline'/), "script-src must not allow unsafe-inline");
    assert.equal(headers["x-content-type-options"], "nosniff");
    assert.equal(headers["x-frame-options"], "DENY");

    // Verify desktop Classic layout
    await assertNoHeaderOrDockOverflow(page, "desktop-1280-classic");
    if (captureDir) await page.screenshot({ path: path.join(captureDir, "classic_desktop.png") });

    // Verify Classic <-> Anime toggle + desktop Anime layout
    const initialTheme = await page.getAttribute("html", "data-theme");
    await page.click("#btn-theme-mode");
    await page.waitForTimeout(350);
    const toggledTheme = await page.getAttribute("html", "data-theme");
    assert.notEqual(toggledTheme, initialTheme, "Theme toggle did not switch data-theme");
    await assertNoHeaderOrDockOverflow(page, "desktop-1280-anime");
    if (captureDir) await page.screenshot({ path: path.join(captureDir, "anime_desktop.png") });
    await page.click("#btn-theme-mode");
    await page.waitForTimeout(250);

    // Verify Settings drawer controls exist
    await page.click("#btn-settings");
    await page.waitForSelector("#settings-drawer:not([hidden])");
    for (const sel of ["#btn-push-toggle", "#btn-companion-pair", "#btn-vault-save", "#btn-vault-load"]) {
      assert.ok(await page.locator(sel).count(), `Missing ${sel}`);
    }
    await page.click("#btn-close-settings");
    await page.waitForSelector("#settings-drawer[hidden]", { state: "attached" });

    // Verify Systems drawer Studio Library exists
    await page.click("#btn-drawer-systems");
    await page.waitForSelector("#drawer-systems:not([hidden])");
    assert.ok(await page.locator("#studio-library-list").count(), "Missing #studio-library-list");
    await page.click("#btn-close-systems");
    await page.waitForSelector("#drawer-systems[hidden]", { state: "attached" });

    // Verify attachment upload flow completes (not just optimistic placeholder)
    await page.setInputFiles("#input-file-attach", {
      name: "hello.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("Hello from Playwright E2E"),
    });
    await page.waitForSelector("#attachment-strip .att-chip:not(.is-uploading)", { timeout: 10000 });

    // Verify Live voice pill exists
    assert.ok(await page.locator("#btn-live-voice").count(), "Missing #btn-live-voice");

    // Multi-viewport Classic & Anime header/dock non-overflow regression suite
    for (const vp of [
      { width: 412, height: 915 },
      { width: 390, height: 844 },
      { width: 360, height: 780 },
    ]) {
      await page.setViewportSize(vp);
      await page.waitForTimeout(200);
      await assertNoHeaderOrDockOverflow(page, `mobile-${vp.width}-classic`);
      if (captureDir && vp.width === 390) {
        await page.screenshot({ path: path.join(captureDir, "classic_mobile.png") });
      }
      await page.click("#btn-theme-mode");
      await page.waitForTimeout(350);
      await assertNoHeaderOrDockOverflow(page, `mobile-${vp.width}-anime`);
      if (captureDir && vp.width === 390) {
        await page.screenshot({ path: path.join(captureDir, "anime_mobile.png") });
      }
      await page.click("#btn-theme-mode");
      await page.waitForTimeout(200);
    }

    // Worst-case mobile density: signed-in avatar + archive badge + install btn + STOP pill visible at 360px
    await page.setViewportSize({ width: 360, height: 780 });
    await page.evaluate(() => {
      document.getElementById("auth-wrap")?.removeAttribute("hidden");
      document.getElementById("btn-auth")?.setAttribute("hidden", "");
      document.getElementById("btn-account")?.removeAttribute("hidden");
      document.getElementById("btn-pwa-install")?.removeAttribute("hidden");
      const badge = document.getElementById("badge-console");
      if (badge) {
        badge.textContent = "7";
        badge.removeAttribute("hidden");
      }
      const stop = document.getElementById("btn-interrupt");
      if (stop) {
        stop.disabled = false;
        stop.removeAttribute("hidden");
      }
    });
    await page.waitForTimeout(150);
    await assertNoHeaderOrDockOverflow(page, "mobile-360-worst-case-classic");
    await page.click("#btn-theme-mode");
    await page.waitForTimeout(300);
    await assertNoHeaderOrDockOverflow(page, "mobile-360-worst-case-anime");

    assert.equal(pageErrors.length, 0, `Uncaught page errors before Studio check: ${pageErrors.join("; ")}`);

    // Verify Systems -> Studio Library direct Lyria 4 generator form fits cleanly at 360px
    await page.click("#btn-drawer-systems");
    await page.waitForSelector("#drawer-systems:not([hidden])");
    await page.waitForTimeout(200);
    const studioCheck = await page.evaluate(() => {
      const ids = [
        "form-studio-generate",
        "input-studio-prompt",
        "select-studio-model",
        "select-studio-format",
        "btn-studio-generate",
        "studio-library-list",
        "studio-library-count",
      ];
      const missing = ids.filter((id) => !document.getElementById(id));
      const drawer = document.getElementById("drawer-systems");
      const form = document.getElementById("form-studio-generate");
      const btn = document.getElementById("btn-studio-generate");
      const dRect = drawer?.getBoundingClientRect();
      const fRect = form?.getBoundingClientRect();
      const bRect = btn?.getBoundingClientRect();
      return {
        missing,
        overflowDrawer: drawer ? drawer.scrollWidth > drawer.clientWidth + 1 : false,
        formInside: Boolean(dRect && fRect && fRect.right <= dRect.right + 1 && fRect.left >= dRect.left - 1),
        btnInside: Boolean(dRect && bRect && bRect.right <= dRect.right + 1 && bRect.left >= dRect.left - 1),
      };
    });
    assert.deepEqual(studioCheck.missing, [], `Missing Studio Library elements: ${studioCheck.missing.join(", ")}`);
    assert.equal(studioCheck.overflowDrawer, false, "Systems drawer has horizontal overflow at 360px");
    assert.equal(studioCheck.formInside, true, "Studio generator form clips outside Systems drawer");
    assert.equal(studioCheck.btnInside, true, "Studio GENERATE button clips outside Systems drawer");

    assert.equal(pageErrors.length, 0, `Uncaught page errors: ${pageErrors.join("; ")}`);
    console.log("Playwright HUD smoke tests passed.");
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});

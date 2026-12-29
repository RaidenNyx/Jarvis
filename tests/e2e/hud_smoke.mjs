import assert from "node:assert/strict";
import { chromium } from "playwright";

const baseUrl = (process.argv[2] || "http://127.0.0.1:8765").replace(/\/$/, "");

async function main() {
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

    // Verify Classic <-> Anime toggle
    const initialTheme = await page.getAttribute("html", "data-theme");
    await page.click("#btn-theme-mode");
    const toggledTheme = await page.getAttribute("html", "data-theme");
    assert.notEqual(toggledTheme, initialTheme, "Theme toggle did not switch data-theme");
    await page.click("#btn-theme-mode");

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

    // Check mobile viewport horizontal overflow
    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForTimeout(200);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.ok(overflow <= 2, `Mobile horizontal overflow detected: ${overflow}px`);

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

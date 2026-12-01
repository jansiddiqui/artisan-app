import { expect, test } from "@playwright/test";

// Run with: npm run test:pwa   (uses playwright.pwa.config.ts: production build, dead API)

test("production build is an installable PWA that never caches the API", async ({ page, context }) => {
  await page.goto("/");

  // Manifest + icons
  const manifestHref = await page.locator('link[rel="manifest"]').getAttribute("href");
  expect(manifestHref).toBeTruthy();
  const manifest = await (await page.request.get(manifestHref!)).json();
  expect(manifest.name).toBe("Kaarigar Connect");
  expect(manifest.display).toBe("standalone");
  for (const icon of manifest.icons) {
    expect((await page.request.get(`/${icon.src}`)).status()).toBe(200);
  }

  // Service worker registers and takes control
  await page.evaluate(() => navigator.serviceWorker.ready);
  await page.reload();
  expect(await page.evaluate(() => !!navigator.serviceWorker.controller)).toBe(true);

  // Cold start: the API never answers, so the friendly banner appears (not an error)
  await expect(page.getByTestId("wake-banner")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("wake-banner")).toContainText("Waking up the server");

  // Only the app shell is cached: no cache entry points at the API origin
  const cached = await page.evaluate(async () => {
    const urls: string[] = [];
    for (const name of await caches.keys()) {
      for (const req of await (await caches.open(name)).keys()) urls.push(req.url);
    }
    return urls;
  });
  expect(cached.length).toBeGreaterThan(5);
  expect(cached.every((u) => u.startsWith("http://localhost:4174/"))).toBe(true);

  // Deep link (SPA route) works, also offline thanks to the precached shell
  await context.setOffline(true);
  await page.goto("/seller/inbox");
  await expect(page.locator("header")).toContainText("Kaarigar Connect");
  await expect(page).toHaveURL(/\/welcome$/); // no user yet -> onboarding
  await context.setOffline(false);
});

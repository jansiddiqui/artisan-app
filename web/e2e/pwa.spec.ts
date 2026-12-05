import { expect, test, type Page, type Route } from "@playwright/test";

// Run with: npm run test:pwa   (uses playwright.pwa.config.ts: production build, dead API)

const API = "http://127.0.0.1:9"; // VITE_API_URL of the PWA test build
const INTERSTITIAL = "<!doctype html><html><body><h1>Starting your app...</h1></body></html>";
const CORS = { "access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*" };

type Mode = "html" | "html-no-cors" | "ok";

/** Fake backend: "html" = the host's start page (readable), "html-no-cors" = the same page
 *  without CORS headers (fetch fails, like a real cross-origin interstitial), "ok" = our API. */
async function fakeApi(page: Page, initial: Mode) {
  const state = { mode: initial, calls: [] as string[] };
  await page.route(`${API}/**`, async (route: Route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: CORS });
    state.calls.push(`${req.method()} ${path} ${state.mode}`);
    if (state.mode !== "ok") {
      return route.fulfill({ status: 200, contentType: "text/html", body: INTERSTITIAL,
                             headers: state.mode === "html" ? CORS : {} });
    }
    const json = (body: unknown, status = 200) =>
      route.fulfill({ status, contentType: "application/json", headers: CORS, body: JSON.stringify(body) });
    if (path === "/health") return json({ status: "ok" });
    if (path === "/users") {
      const b = req.postDataJSON();
      return json({ id: "11111111-1111-1111-1111-111111111111", created_at: "2026-12-03T00:00:00Z", ...b }, 201);
    }
    if (path === "/products") return json([]);
    return json({ detail: "not found" }, 404);
  });
  return state;
}

test.describe("waking a sleeping backend (Voroa/Render start page)", () => {
  // The service worker would hide these fetches from page.route.
  test.use({ serviceWorkers: "block" });

  for (const mode of ["html", "html-no-cors"] as const) {
    test(`/health answering the HTML start page (${mode}) keeps the banner until real JSON`, async ({ page }) => {
      const api = await fakeApi(page, mode);
      await page.goto("/");
      await expect(page.getByTestId("wake-banner")).toBeVisible({ timeout: 10_000 });
      await expect(page.getByTestId("wake-banner")).toContainText("Waking up the server");
      await page.waitForTimeout(4_000); // a few more /health tries, still HTML
      await expect(page.getByTestId("wake-banner")).toBeVisible();
      expect(api.calls.filter((c) => c.startsWith("GET /health")).length).toBeGreaterThan(1);

      api.mode = "ok";
      await expect(page.getByTestId("wake-banner")).toBeHidden({ timeout: 10_000 });
      await expect(page.getByTestId("wake-failed")).toHaveCount(0);
    });
  }

  test("an API call that gets HTML waits for the server and is retried, not crashed", async ({ page }) => {
    const api = await fakeApi(page, "ok");
    await page.goto("/");
    await page.getByTestId("onb-name").fill("Asha");
    await page.getByTestId("onb-role-seller").click();

    api.mode = "html"; // the server fell asleep: the next request gets the start page
    await page.getByTestId("onb-start").click();
    await expect(page.getByTestId("wake-banner")).toBeVisible({ timeout: 10_000 });
    await expect(page.getByRole("alert")).toHaveCount(0); // no error, no crash

    api.mode = "ok";
    await expect(page).toHaveURL(/\/seller$/, { timeout: 15_000 });
    await expect(page.getByTestId("wake-banner")).toBeHidden();
    const posts = api.calls.filter((c) => c.startsWith("POST /users"));
    expect(posts).toEqual(["POST /users html", "POST /users ok"]); // retried exactly once
  });

  test("after 90 s of HTML the banner turns into an error with a working Retry button", async ({ page }) => {
    await page.clock.install();
    const api = await fakeApi(page, "html");
    await page.goto("/");
    const start = await page.evaluate(() => Date.now());
    const failed = page.getByTestId("wake-failed");
    for (let i = 0; i < 60 && !(await failed.isVisible()); i++) {
      await page.clock.fastForward(3_000);
      await page.waitForTimeout(100);
    }
    await expect(failed).toBeVisible();
    await expect(failed).toContainText("not answering");
    const waited = (await page.evaluate(() => Date.now())) - start;
    expect(waited).toBeGreaterThanOrEqual(85_000);
    expect(waited).toBeLessThanOrEqual(100_000);

    api.mode = "ok";
    await page.getByTestId("wake-retry").click();
    await expect(failed).toBeHidden({ timeout: 10_000 });
    await expect(page.getByTestId("wake-banner")).toBeHidden({ timeout: 10_000 });
  });
});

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
  await expect(page.getByRole("img", { name: "Kaarigar Connect" })).toBeVisible(); // header logo
  await expect(page.locator("h1")).toContainText("Welcome to Kaarigar Connect");
  await expect(page).toHaveURL(/\/welcome$/); // no user yet -> onboarding
  await context.setOffline(false);
});

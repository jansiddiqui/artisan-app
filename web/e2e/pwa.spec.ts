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

test.describe("polling", () => {
  test.use({ serviceWorkers: "block" });

  test("seller home: one shared poller per endpoint, every 10 s, paused while hidden", async ({ page }) => {
    const seller = { id: "22222222-2222-2222-2222-222222222222", name: "Asha", role: "seller",
                     preferred_lang: "en", created_at: "2026-12-01T00:00:00Z" };
    await page.addInitScript((u) => {
      localStorage.setItem("kc.users", JSON.stringify([u]));
      localStorage.setItem("kc.currentUser", JSON.stringify(u.id));
    }, seller);

    const hits: { path: string; at: number }[] = [];
    await page.route(`${API}/**`, async (route) => {
      const req = route.request();
      if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: CORS });
      const path = new URL(req.url()).pathname;
      hits.push({ path, at: await page.evaluate(() => Date.now()).catch(() => 0) });
      const body = path === "/health" ? { status: "ok" } : [];
      return route.fulfill({ status: 200, contentType: "application/json", headers: CORS, body: JSON.stringify(body) });
    });
    const count = (p: string) => hits.filter((h) => h.path === p).length;
    const PENDING = `/sellers/${seller.id}/pending`;
    const PRODUCTS = `/sellers/${seller.id}/products`;

    await page.clock.install();
    await page.goto("/seller");
    await expect(page.getByRole("heading", { level: 1 })).toContainText("Namaste, Asha");
    await page.waitForTimeout(500);
    // Nav badge + seller home share one /pending poller: one request each at start.
    expect(count(PENDING)).toBe(1);
    expect(count(PRODUCTS)).toBe(1);
    await expect(page.getByTestId("empty-add-product")).toBeVisible(); // empty state offers "Add product"

    for (let s = 0; s < 30; s++) {          // 30 s of (fake) time on seller home
      await page.clock.fastForward(1_000);
      await page.waitForTimeout(40);
    }
    // t = 0, 10, 20, 30 -> at most 4 requests per endpoint in 30 s (was ~9 /pending before).
    expect(count(PENDING)).toBeGreaterThanOrEqual(3);
    expect(count(PENDING)).toBeLessThanOrEqual(4);
    expect(count(PRODUCTS)).toBeLessThanOrEqual(4);
    expect(count("/health")).toBe(1);
    // Never two /pending requests back to back.
    const times = hits.filter((h) => h.path === PENDING).map((h) => h.at);
    for (let i = 1; i < times.length; i++) expect(times[i] - times[i - 1]).toBeGreaterThanOrEqual(9_000);

    // Hidden tab: no polling at all.
    const setVisibility = (state: "hidden" | "visible") => page.evaluate((s) => {
      Object.defineProperty(document, "visibilityState", { configurable: true, get: () => s });
      document.dispatchEvent(new Event("visibilitychange"));
    }, state);
    await setVisibility("hidden");
    const before = hits.length;
    for (let s = 0; s < 30; s++) {
      await page.clock.fastForward(1_000);
      await page.waitForTimeout(20);
    }
    expect(hits.length).toBe(before);

    // Visible again: one catch-up request per endpoint, then the normal rhythm.
    await setVisibility("visible");
    await page.waitForTimeout(500);
    expect(hits.slice(before).map((h) => h.path).sort()).toEqual([PENDING, PRODUCTS].sort());
  });
});

test.describe("error messages", () => {
  test.use({ serviceWorkers: "block" });
  const SAMPLE = new URL("../../backend/scripts/sample.jpg", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");

  async function sellerOnAddPage(page: Page, analyze: (route: Route) => Promise<void>) {
    const u = { id: "33333333-3333-3333-3333-333333333333", name: "Asha", role: "seller", preferred_lang: "en", created_at: "2026-12-01T00:00:00Z" };
    await page.addInitScript((user) => {
      localStorage.setItem("kc.users", JSON.stringify([user]));
      localStorage.setItem("kc.currentUser", JSON.stringify(user.id));
    }, u);
    await page.route(`${API}/**`, async (route) => {
      const req = route.request();
      if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: CORS });
      const path = new URL(req.url()).pathname;
      if (path === "/catalog/analyze") return analyze(route);
      const body = path === "/health" ? { status: "ok" } : [];
      return route.fulfill({ status: 200, contentType: "application/json", headers: CORS, body: JSON.stringify(body) });
    });
    await page.goto("/seller/add");
    await page.getByTestId("photo-input").setInputFiles(SAMPLE);
    await page.getByTestId("analyze").click();
  }

  test("AI credits used up shows the credits message, not 'check your internet'", async ({ page }) => {
    await sellerOnAddPage(page, (route) => route.fulfill({
      status: 503, contentType: "application/json", headers: CORS,
      body: JSON.stringify({ code: "ai_credits_exhausted", message: "AI credits are used up. Please contact the admin." }),
    }));
    const alert = page.getByRole("alert");
    await expect(alert).toContainText("AI credits are used up");
    await expect(alert).not.toContainText("internet");
  });

  test("a real network failure says 'check your internet'", async ({ page }) => {
    await sellerOnAddPage(page, (route) => route.abort("internetdisconnected"));
    await expect(page.getByRole("alert")).toContainText("Check your internet");
  });
});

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

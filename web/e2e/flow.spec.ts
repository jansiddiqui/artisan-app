import { expect, test, type Locator, type Page } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SHOTS = path.join(here, "..", "screenshots");
const SAMPLE = path.join(here, "..", "..", "backend", "scripts", "sample.jpg");

/** Phone-viewport screenshot (what a user sees), after images and fonts have loaded.
 *  By default from the top of the page; pass `at` to scroll an element into view first. */
async function shot(page: Page, name: string, at?: Locator) {
  await page.evaluate(async () => {
    const imgs = [...document.images];
    imgs.forEach((i) => { i.loading = "eager"; });
    await Promise.all(imgs.map((i) => (i.complete && i.naturalWidth) ? null
      : new Promise((done) => { i.addEventListener("load", done); i.addEventListener("error", done); setTimeout(done, 8000); })));
    await document.fonts.ready;
  });
  if (at) await at.evaluate((el) => el.scrollIntoView({ block: "center" }));
  else await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(350); // let entrance transitions settle
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`) });
}

/** Scrolled to the very bottom, the page's last item must end above the floating nav pill /
 *  sticky action bar (the page reserves bar + safe area + 24 px). */
async function expectBottomClear(page: Page, last: Locator) {
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  await page.waitForTimeout(150);
  const item = await last.boundingBox();
  const bar = await page.locator('[data-testid="bottom-nav"], [data-testid="action-bar"]').first().boundingBox();
  expect(item && bar).toBeTruthy();
  expect(item!.y + item!.height).toBeLessThanOrEqual(bar!.y - 16);
}

/** Toasts float just above the bottom bar, in the lower half of the screen (never on headings). */
async function expectToastAboveBar(page: Page, text: string) {
  const toast = page.getByTestId("toast");
  await expect(toast).toContainText(text);
  const box = await toast.boundingBox();
  const bar = await page.locator('[data-testid="bottom-nav"], [data-testid="action-bar"]').first().boundingBox();
  const viewport = page.viewportSize()!;
  expect(box!.y).toBeGreaterThan(viewport.height / 2);
  expect(box!.y + box!.height).toBeLessThanOrEqual(bar!.y);
}

async function switchTo(page: Page, name: string) {
  await page.getByTestId("header-settings").click();
  await page.getByTestId(`switch-${name}`).click();
}

test("seller lists a product, buyer makes an offer, seller approves, buyer sees the reply", async ({ page }) => {
  // The "E2E-" prefix lets backend/scripts/cleanup_test_data.py find and delete these users.
  const stamp = Date.now().toString().slice(-6);
  const seller = `E2E-Asha-${stamp}`;
  const buyer = `E2E-Ravi-${stamp}`;

  // ---------------------------------------------------------------- seller onboarding
  await page.goto("/");
  await expect(page).toHaveURL(/\/welcome$/);
  await page.getByTestId("onb-lang-en").click();
  await page.getByTestId("onb-name").fill(seller);
  await page.getByTestId("onb-role-seller").click();
  await shot(page, "01-onboarding");
  await page.getByTestId("onb-start").click();
  await expect(page).toHaveURL(/\/seller$/);

  // ---------------------------------------------------------------- add product
  await page.getByTestId("fab-add").click();
  await page.getByTestId("photo-input").setInputFiles(SAMPLE);
  await expect(page.getByTestId("photo-preview")).toBeVisible();
  await shot(page, "02-add-photo");
  await page.getByTestId("analyze").click();
  await expect(page.getByTestId("loading")).toBeVisible();
  await shot(page, "03-ai-progress");
  await expect(page.getByTestId("attributes")).toBeVisible({ timeout: 60_000 });
  const productId = page.url().split("/").pop()!;
  await expect(page.getByTestId("attributes")).toContainText("Seen in photo");
  await shot(page, "04-what-the-ai-saw");

  await page.getByTestId("saw-continue").click();
  await page.getByTestId("answer-0").fill("terracotta clay");
  await page.getByTestId("answer-1").fill("22 cm tall");
  await page.getByTestId("price").fill("800");
  await page.getByTestId("floor").fill("650");
  await page.getByTestId("discount").fill("15");
  await page.getByTestId("add-tier").click();
  await page.getByTestId("delivery").fill("5-7 days");
  await shot(page, "05-your-details");
  await shot(page, "06-pricing-floor", page.getByTestId("floor"));

  // "Create my listing" fails once (AI busy): every answer and price must survive,
  // also across a page refresh, and the retry must succeed.
  const generateUrl = /\/catalog\/[^/]+\/generate/;
  await page.route(generateUrl, (route) => route.fulfill({
    status: 503, contentType: "application/json",
    headers: { "access-control-allow-origin": "*" },
    body: JSON.stringify({ code: "ai_busy", message: "AI is busy, please try again." }),
  }), { times: 1 });
  const expected: [string, string][] = [
    ["answer-0", "terracotta clay"], ["answer-1", "22 cm tall"], ["price", "800"], ["floor", "650"],
    ["discount", "15"], ["tier-min-0", "10"], ["tier-pct-0", "10"], ["delivery", "5-7 days"],
  ];
  await page.getByTestId("generate").click();
  await expect(page.getByRole("alert")).toContainText("AI is busy", { timeout: 30_000 });
  for (const [id, value] of expected) await expect(page.getByTestId(id)).toHaveValue(value);
  await page.reload();
  await page.getByTestId("saw-continue").click();
  for (const [id, value] of expected) await expect(page.getByTestId(id)).toHaveValue(value);
  await page.getByTestId("generate").click();
  await expect(page.getByTestId("verified")).toBeVisible({ timeout: 90_000 });
  await expect(page.getByTestId("edit-title")).toHaveValue(/Terracotta Clay/i);
  await shot(page, "07-review-listing");
  await expect(page.getByTestId("app-header")).toHaveAttribute("data-scrolled", "false");
  await expectBottomClear(page, page.getByTestId("saw-details"));
  await expect(page.getByTestId("app-header")).toHaveAttribute("data-scrolled", "true"); // frosted once scrolled
  await page.getByTestId("publish").click();
  await expect(page.getByTestId("review-note")).toBeVisible();
  await expectToastAboveBar(page, "Published");

  await page.getByTestId("header-back").click();
  await expect(page).toHaveURL(/\/seller$/);
  await expect(page.getByTestId("product-row").first()).toContainText("Published");
  await expect(page.getByRole("heading", { level: 1 })).toContainText(`Namaste, ${seller}`); // whitespace split only
  await shot(page, "08-seller-home");
  await expectBottomClear(page, page.getByTestId("product-row").last());

  // ---------------------------------------------------------------- buyer (Hindi UI)
  await page.getByTestId("header-settings").click();
  await page.getByTestId("add-user").click();
  await page.getByTestId("onb-lang-hi").click();
  await page.getByTestId("onb-name").fill(buyer);
  await page.getByTestId("onb-role-buyer").click();
  await page.getByTestId("onb-start").click();
  await expect(page).toHaveURL(/\/shop$/);
  await expect(page.getByTestId("shop-card").first()).toBeVisible();
  await shot(page, "09-buyer-shop-hindi");
  await expectBottomClear(page, page.getByTestId("shop-card").last());

  await page.goto(`/shop/${productId}`);
  await expect(page.getByTestId("product-title")).toContainText("Terracotta Clay");
  await shot(page, "10-product-detail");

  await page.getByTestId("chat-offer").click();
  await expect(page).toHaveURL(/\/chats\//);
  const chatUrl = new URL(page.url()).pathname;
  await page.getByTestId("chat-input").fill("Bhaiya 500 mein de do na");
  await page.getByTestId("chat-send").click();
  await expect(page.getByTestId("waiting")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("chat-product")).toBeVisible({ timeout: 15_000 });
  await shot(page, "11-buyer-chat-waiting");

  // ---------------------------------------------------------------- seller approves
  await switchTo(page, seller);
  await expect(page.getByTestId("pending-banner")).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("nav-nav.inbox").click();
  // Lists poll every 5 s, so a single failed refresh (flaky DB connection) recovers by itself.
  await expect(page.getByTestId("inbox-item").first()).toBeVisible({ timeout: 20_000 });
  await shot(page, "12-seller-inbox");
  await expectBottomClear(page, page.getByTestId("inbox-item").last());
  await page.getByTestId("inbox-item").first().click();
  const card = page.getByTestId("draft-card");
  await expect(card.getByTestId("buyer-text")).toContainText("500", { timeout: 20_000 });
  await expect(card.getByTestId("option-0")).toContainText("680"); // policy counter, never below 650
  await shot(page, "13-reply-detail");
  await page.getByTestId("send-reply").click();
  await expect(page).toHaveURL(/\/seller\/inbox$/);
  await expectToastAboveBar(page, "Reply sent");

  // ---------------------------------------------------------------- buyer sees the reply
  await switchTo(page, buyer);
  await page.goto(chatUrl);
  await expect(page.getByTestId("msg-seller")).toContainText("680", { timeout: 15_000 });
  await expect(page.getByTestId("waiting")).toHaveCount(0);
  await expect(page.getByTestId("chat-product")).toBeVisible({ timeout: 15_000 });
  await shot(page, "14-buyer-chat-reply");
  await expectBottomClear(page, page.getByTestId("msg-seller").last());

  await page.goto("/chats");
  await expect(page.getByTestId("chat-row").first()).toBeVisible({ timeout: 20_000 });
  await expectBottomClear(page, page.getByTestId("chat-row").last());

  // ---------------------------------------------------------------- mock order
  await page.goto(`/buy/${productId}`);
  await page.getByTestId("qty-plus").click();
  await expect(page.getByTestId("total")).toContainText("1,600");
  await page.getByTestId("place-order").click();
  await expect(page.getByTestId("order-done")).toBeVisible();
  await shot(page, "15-order-placed");
});

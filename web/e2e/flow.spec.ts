import { expect, test, type Page } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SHOTS = path.join(here, "..", "screenshots");
const SAMPLE = path.join(here, "..", "..", "backend", "scripts", "sample.jpg");

/** Full-page screenshot with all images loaded and the fixed bottom nav placed at the end
 *  (otherwise it is painted over the middle of a tall page). */
async function shot(page: Page, name: string) {
  await page.evaluate(async () => {
    const imgs = [...document.images];
    imgs.forEach((i) => { i.loading = "eager"; });
    await Promise.all(imgs.map((i) => (i.complete && i.naturalWidth) ? null
      : new Promise((done) => { i.addEventListener("load", done); i.addEventListener("error", done); setTimeout(done, 8000); })));
  });
  // Tailwind 4 centres the nav with the CSS `translate` property, so reset that too.
  const style = await page.addStyleTag({
    content: "nav { position: static !important; translate: none !important; transform: none !important; }"
      + " header { position: static !important; }",
  });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: true });
  await style.evaluate((el) => el.remove());
}

async function switchTo(page: Page, name: string) {
  await page.getByTestId("nav-nav.settings").click();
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
  await page.getByTestId("add-product").click();
  await page.getByTestId("photo-input").setInputFiles(SAMPLE);
  await expect(page.getByTestId("photo-preview")).toBeVisible();
  await shot(page, "02-add-photo");
  await page.getByTestId("analyze").click();
  await expect(page.getByTestId("loading")).toBeVisible();
  await expect(page.getByTestId("attributes")).toBeVisible({ timeout: 60_000 });
  const productId = page.url().split("/").pop()!;
  await expect(page.getByTestId("attributes")).toContainText("Seen in photo");
  await shot(page, "03-what-the-ai-saw");

  await page.getByTestId("saw-continue").click();
  await page.getByTestId("answer-0").fill("terracotta clay");
  await page.getByTestId("answer-1").fill("22 cm tall");
  await page.getByTestId("price").fill("800");
  await page.getByTestId("floor").fill("650");
  await page.getByTestId("discount").fill("15");
  await page.getByTestId("add-tier").click();
  await page.getByTestId("delivery").fill("5-7 days");
  await shot(page, "04-questions-and-pricing");
  await page.getByTestId("generate").click();
  await expect(page.getByTestId("verified")).toBeVisible({ timeout: 90_000 });
  await expect(page.getByTestId("edit-title")).toHaveValue(/Terracotta Clay/i);
  await shot(page, "05-review-listing");
  await page.getByTestId("publish").click();
  await expect(page.getByTestId("review-note")).toBeVisible();

  await page.getByTestId("nav-nav.home").click();
  await expect(page.getByTestId("product-row").first()).toContainText("Published");
  await shot(page, "06-seller-home");

  // ---------------------------------------------------------------- buyer (Hindi UI)
  await page.getByTestId("nav-nav.settings").click();
  await page.getByTestId("add-user").click();
  await page.getByTestId("onb-lang-hi").click();
  await page.getByTestId("onb-name").fill(buyer);
  await page.getByTestId("onb-role-buyer").click();
  await page.getByTestId("onb-start").click();
  await expect(page).toHaveURL(/\/shop$/);
  await expect(page.getByTestId("shop-card").first()).toBeVisible();
  await shot(page, "07-buyer-shop-hindi");

  await page.goto(`/shop/${productId}`);
  await expect(page.getByTestId("product-title")).toContainText("Terracotta Clay");
  await shot(page, "08-product-detail");

  await page.getByTestId("chat-offer").click();
  await expect(page).toHaveURL(/\/chats\//);
  const chatUrl = new URL(page.url()).pathname;
  await page.getByTestId("chat-input").fill("Bhaiya 500 mein de do na");
  await page.getByTestId("chat-send").click();
  await expect(page.getByTestId("waiting")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("chat-product")).toBeVisible({ timeout: 15_000 });
  await shot(page, "09-buyer-chat-waiting");

  // ---------------------------------------------------------------- seller approves
  await switchTo(page, seller);
  await expect(page.getByTestId("pending-banner")).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("nav-nav.inbox").click();
  const card = page.getByTestId("draft-card").first();
  await expect(card.getByTestId("buyer-text")).toContainText("500");
  await expect(card.getByTestId("option-0")).toContainText("680"); // policy counter, never below 650
  await shot(page, "10-seller-inbox");
  await card.getByTestId("approve-0").click();
  await expect(page.getByRole("status")).toContainText("Reply sent");

  // ---------------------------------------------------------------- buyer sees the reply
  await switchTo(page, buyer);
  await page.goto(chatUrl);
  await expect(page.getByTestId("msg-seller")).toContainText("680", { timeout: 15_000 });
  await expect(page.getByTestId("waiting")).toHaveCount(0);
  await expect(page.getByTestId("chat-product")).toBeVisible({ timeout: 15_000 });
  await shot(page, "11-buyer-chat-reply");

  // ---------------------------------------------------------------- mock order
  await page.goto(`/buy/${productId}`);
  await page.getByTestId("qty-plus").click();
  await expect(page.getByTestId("total")).toContainText("1,600");
  await page.getByTestId("place-order").click();
  await expect(page.getByTestId("order-done")).toBeVisible();
  await shot(page, "12-order-placed");
});

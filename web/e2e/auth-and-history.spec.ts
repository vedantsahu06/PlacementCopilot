import { expect, test, type Page } from "@playwright/test";

const PASSWORD = "correct horse battery 1";

/** Upload the bundled sample, wait for the app to move on, then return to Upload. */
async function uploadSample(page: Page) {
  await page.getByRole("button", { name: "Try the sample resume" }).click();
  await expect(page.getByText(/^Parsed .+\.pdf/)).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: "Upload resume", exact: true }).first().click();
}

async function createAccount(page: Page, email: string) {
  await page.goto("/");
  await page.getByRole("button", { name: "Create account" }).first().click();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel(/Password/).fill(PASSWORD);
  await page.locator("form").getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("button", { name: /Sign out/ })).toBeVisible();
}

test("sign up, upload, see history, sign out, sign back in", async ({ page }) => {
  const email = `e2e-${Date.now()}@example.com`;
  await createAccount(page, email);

  // The access token is kept in memory only.
  const stored = await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }));
  expect(stored).not.toMatch(/eyJ[\w-]+\.[\w-]+\./);

  await uploadSample(page);
  const history = page.getByTestId("resume-history");
  await expect(history.getByRole("button")).toHaveCount(1);
  await expect(history).toContainText("arjun_mehta_resume.pdf");

  // A reload restores the session from the httpOnly refresh cookie.
  await page.reload();
  await expect(page.getByRole("button", { name: /Sign out/ })).toBeVisible();

  await page.getByRole("button", { name: /Sign out/ }).click();
  await expect(page.getByLabel("Email")).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Email")).toBeVisible(); // the cookie was revoked

  await page.getByLabel("Email").fill(email);
  await page.getByLabel(/Password/).fill(PASSWORD);
  await page.locator("form").getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("button", { name: /Sign out/ })).toBeVisible();
});

test("a second account cannot see the first account's resumes", async ({ browser }) => {
  const first = await browser.newPage();
  await createAccount(first, `owner-${Date.now()}@example.com`);
  await uploadSample(first);
  await expect(first.getByTestId("resume-history").getByRole("button")).toHaveCount(1);

  const second = await browser.newPage(); // separate context: no shared cookies
  await createAccount(second, `other-${Date.now()}@example.com`);
  await expect(second.getByRole("button", { name: "Try the sample resume" })).toBeVisible();
  await expect(second.getByTestId("resume-history")).toContainText("No uploads yet");
  await expect(second.getByTestId("resume-history").getByRole("button")).toHaveCount(0);
});

test("unknown API paths and anonymous calls get JSON errors", async ({ request }) => {
  const anonymous = await request.get("/api/resumes");
  expect(anonymous.status()).toBe(401);
  const missing = await request.get("/api/does-not-exist");
  expect(missing.status()).toBe(404);
  expect(missing.headers()["content-type"]).toContain("application/json");
});

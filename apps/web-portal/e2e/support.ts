import { expect, type Page } from "@playwright/test";

export async function signIn(page: Page, username: string) {
  await page.goto("/");
  await page.getByRole("link", { name: "Sign in with Keycloak" }).click();
  await page.locator("#username").fill(username);
  await page.locator("#password").fill(`${username}-demo`);
  await page.locator("#kc-login").click();
  await expect(page.getByRole("combobox", { name: "Team" })).toBeVisible();
}

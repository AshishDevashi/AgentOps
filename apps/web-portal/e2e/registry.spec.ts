import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

export async function signIn(page: Page, username: string) {
  await page.goto("/");
  await page.getByRole("link", { name: "Sign in with Keycloak" }).click();
  await page.locator("#username").fill(username);
  await page.locator("#password").fill(`${username}-demo`);
  await page.locator("#kc-login").click();
  await expect(page.getByRole("combobox", { name: "Team" })).toBeVisible();
}

test("publish a validated manifest and scope the registry by team", async ({
  page,
  browser,
}) => {
  await signIn(page, "local-operator");
  await page
    .getByRole("navigation", { name: "Main navigation" })
    .getByRole("link", { name: "Agents" })
    .click();
  await page.getByRole("link", { name: "New agent" }).click();
  await page.getByLabel("Agent name").fill("Playwright investigator");
  await page.getByLabel("Manifest name").fill("cloud-investigator");
  await page.getByRole("button", { name: "Create agent" }).click();
  await expect(
    page.getByRole("heading", { name: "Playwright investigator" }),
  ).toBeVisible();
  const agent = page.url();
  const source = readFileSync("../../contracts/AGENT_MANIFEST.md", "utf8")
    .split("```yaml\n")[1]
    .split("```")[0];
  await page
    .getByRole("textbox", { name: "Manifest", exact: true })
    .fill("invalid: true");
  await page.getByRole("button", { name: "Validate manifest" }).click();
  await expect(page.getByRole("alert")).toContainText("Manifest failed");
  await expect(
    page.getByRole("button", { name: "Publish version" }),
  ).toBeDisabled();
  await page
    .getByRole("textbox", { name: "Manifest", exact: true })
    .fill(source);
  await page.getByRole("button", { name: "Validate manifest" }).click();
  await expect(page.getByText("Validation passed")).toBeVisible();
  await page.getByRole("button", { name: "Publish version" }).click();
  await expect(page.getByText("Version 1", { exact: true })).toBeVisible();
  await page
    .getByRole("navigation", { name: "Main navigation" })
    .getByRole("link", { name: "Agents" })
    .click();
  await expect(
    page.getByRole("link", {
      name: /Playwright investigator cloud-investigator/,
    }),
  ).toBeVisible();
  const escaped = await page.request.get(
    "/api/v1/agents?team_id=20000000-0000-4000-8000-000000000002",
  );
  expect(escaped.status()).toBe(403);
  const session = await page.context().cookies();
  expect(session.some((cookie) => cookie.httpOnly && cookie.secure)).toBe(true);

  const second = await browser.newContext({
    baseURL: new URL(agent).origin,
    ignoreHTTPSErrors: true,
  });
  try {
    const other = await second.newPage();
    await signIn(other, "local-approver");
    await other
      .getByRole("combobox", { name: "Team" })
      .selectOption({ label: "Operations" });
    await other
      .getByRole("navigation", { name: "Main navigation" })
      .getByRole("link", { name: "Agents" })
      .click();
    await expect(
      other.getByText("This team has no registered agents."),
    ).toBeVisible();
    await expect(other.getByRole("link", { name: "New agent" })).toHaveCount(0);
    await other.goto(agent);
    await expect(other.getByRole("alert")).toContainText(
      "unavailable in the selected team",
    );
    await other
      .getByRole("combobox", { name: "Team" })
      .selectOption({ label: "Platform" });
    await other
      .getByRole("navigation", { name: "Main navigation" })
      .getByRole("link", { name: "Agents" })
      .click();
    await expect(
      other.getByRole("link", {
        name: /Playwright investigator cloud-investigator/,
      }),
    ).toBeVisible();
  } finally {
    await second.close();
  }
});

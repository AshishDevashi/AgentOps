import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { signIn } from "./support";

const menu = (page: Page, name: string) =>
  page
    .getByRole("navigation", { name: "Main navigation" })
    .getByRole("link", { name, exact: true });

const state = (page: Page) => page.locator(".page-heading .badge");

async function publishWorkflowAgent(page: Page) {
  await menu(page, "Agents").click();
  await page.getByRole("link", { name: "New agent" }).click();
  await page.getByLabel("Agent name").fill("Operations investigator");
  await page.getByLabel("Manifest name").fill("operations-investigator");
  await page.getByRole("button", { name: "Create agent" }).click();
  const source = readFileSync("../../contracts/AGENT_MANIFEST.md", "utf8")
    .split("```yaml\n")[1]
    .split("```")[0]
    .replace("name: cloud-investigator", "name: operations-investigator")
    .replace("maxToolCalls: 20", "maxToolCalls: 1");
  await page
    .getByRole("textbox", { name: "Manifest", exact: true })
    .fill(source);
  await page.getByRole("button", { name: "Validate manifest" }).click();
  await page.getByRole("button", { name: "Publish version" }).click();
  await expect(page.getByText("Version 1", { exact: true })).toBeVisible();
}

async function startExecution(page: Page, label: string) {
  await menu(page, "Executions").click();
  await page.getByRole("link", { name: "New execution" }).click();
  await page
    .getByRole("combobox", { name: "Agent", exact: true })
    .selectOption({ label: "Operations investigator" }, { timeout: 8000 });
  await page
    .getByRole("combobox", { name: "Published version", exact: true })
    .selectOption({ label: "Version 1" }, { timeout: 8000 });
  await page.getByLabel("Task").fill(`synthetic:propose ${label}`);
  await page.getByRole("button", { name: "Start execution" }).click();
  await expect(state(page)).toHaveText("waiting approval", { timeout: 12_000 });
}

async function review(page: Page, executionUrl: string) {
  await page.goto(executionUrl);
  const request = page
    .getByRole("listitem")
    .filter({ has: page.getByText("Approval", { exact: true }) })
    .filter({ has: page.getByText("pending", { exact: true }) });
  await request.getByRole("link", { name: "Open approval" }).click();
  await expect(
    page.getByRole("heading", { name: "Arguments for review" }),
  ).toBeVisible();
}

test("independent approval, stale decision, reconnect, expiry and cancellation", async ({
  page,
  browser,
}) => {
  test.setTimeout(80_000);
  await signIn(page, "local-operator");
  await publishWorkflowAgent(page);
  const reviewer = await browser.newContext({
    baseURL: new URL(page.url()).origin,
    ignoreHTTPSErrors: true,
  });
  try {
    const approver = await reviewer.newPage();
    await signIn(approver, "local-approver");
    await approver
      .getByRole("combobox", { name: "Team" })
      .selectOption({ label: "Platform" });

    await startExecution(page, "independent review");
    await expect(page.getByText("Connected", { exact: true })).toBeVisible();
    const latest = page.waitForRequest(
      (request) =>
        request.url().endsWith("/events") &&
        Boolean(request.headers()["last-event-id"]),
    );
    await page.context().setOffline(true);
    await expect(page.getByText("Reconnecting…", { exact: true })).toBeVisible({
      timeout: 6500,
    });
    await page.context().setOffline(false);
    expect(Number((await latest).headers()["last-event-id"])).toBeGreaterThan(
      0,
    );

    await review(approver, page.url());
    await approver
      .getByRole("button", { name: "Approve", exact: true })
      .click();
    await approver
      .getByRole("dialog")
      .getByLabel("Reason")
      .fill("Synthetic independent approval");
    await approver.getByRole("button", { name: "Confirm approval" }).click();
    await expect(state(approver)).toHaveText(/approved|consumed/);
    await expect(state(page)).toHaveText("succeeded", { timeout: 12_000 });
    await expect(
      page.getByText("Tool dispatch", { exact: true }).first(),
    ).toBeVisible();
    await menu(page, "Audit log").click();
    await expect(
      page.getByText("tool.dispatch", { exact: true }).first(),
    ).toBeVisible();

    await startExecution(page, "stale review");
    await review(approver, page.url());
    await approver
      .getByRole("button", { name: "Approve", exact: true })
      .click();
    await approver
      .getByRole("dialog")
      .getByLabel("Reason")
      .fill("Stale synthetic approval");
    const approvalUrl = approver.url();
    const competing = await reviewer.newPage();
    try {
      await competing.goto("/");
      await competing
        .getByRole("combobox", { name: "Team" })
        .selectOption({ label: "Platform" });
      await competing.goto(approvalUrl);
      await expect(
        competing.getByRole("heading", { name: "Arguments for review" }),
      ).toBeVisible();
      await competing
        .getByRole("button", { name: "Reject", exact: true })
        .click();
      await competing
        .getByRole("dialog")
        .getByLabel("Reason")
        .fill("Synthetic rejection");
      await competing
        .getByRole("button", { name: "Confirm rejection" })
        .click();
      await expect(state(competing)).toHaveText("rejected");
    } finally {
      await competing.close();
    }
    await approver.getByRole("button", { name: "Confirm approval" }).click();
    await expect(approver.getByRole("alert")).toContainText(
      "unavailable at this revision",
    );
    await approver.getByRole("button", { name: "Close", exact: true }).click();
    await expect(state(page)).toHaveText("failed");
    await expect(page.getByText("Tool dispatch", { exact: true })).toHaveCount(
      0,
    );

    await startExecution(page, "expired review");
    await review(approver, page.url());
    await expect(state(approver)).toHaveText("expired", { timeout: 20_000 });
    await expect(
      approver.getByRole("button", { name: "Approve", exact: true }),
    ).toHaveCount(0);

    await startExecution(page, "cancelled run");
    await page.getByRole("button", { name: "Cancel execution" }).click();
    await page
      .getByRole("dialog")
      .getByLabel("Reason")
      .fill("Synthetic cancellation");
    await page.getByRole("button", { name: "Confirm cancellation" }).click();
    await expect(state(page)).toHaveText("cancelled", { timeout: 12_000 });
  } finally {
    await page.context().setOffline(false);
    await reviewer.close();
  }
});

test("preview the server's current policy decision", async ({ page }) => {
  await signIn(page, "local-auditor");
  await menu(page, "Policies").click();
  await expect(
    page.getByRole("heading", { name: "Draft policy version" }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "infrastructure-readonly" }).click();
  await page.getByLabel("Tool name").fill("aws.ec2.list_instances");
  await page.getByRole("button", { name: "Preview decision" }).click();
  await expect(
    page.getByRole("status").filter({ hasText: "require approval" }),
  ).toBeVisible();
  await page.getByLabel("Remaining tool budget").fill("0");
  await page.getByRole("button", { name: "Preview decision" }).click();
  await expect(
    page.getByRole("status").filter({ hasText: "budget_exhausted" }),
  ).toBeVisible();
});

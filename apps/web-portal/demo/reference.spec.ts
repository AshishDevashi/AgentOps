import { expect, test, type Page, type Video } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { signIn } from "../e2e/support";

const captureDirectory = process.env.AGENTOPS_E2E_CAPTURE_DIR;

const cases = [
  ["aws-infrastructure-investigator", "Synthetic inventory found"],
  ["cloud-security-auditor", "Synthetic review found"],
  ["aws-cost-optimizer", "Synthetic compute cost was USD 1.84"],
  ["incident-investigator", "does not establish a root cause"],
  ["sandbox-remediator", "Synthetic reboot receipt:"],
] as const;

async function capture(page: Page, image: string) {
  if (captureDirectory)
    await page.screenshot({
      path: join(captureDirectory, image),
      fullPage: true,
    });
}

test("all five reference agents and negative cases run end to end in fake mode", async ({
  page,
  browser,
}) => {
  test.setTimeout(100_000);
  await signIn(page, "local-operator");
  const me = await page.request.get("/api/v1/me");
  expect(me.ok()).toBeTruthy();
  const identity = (await me.json()) as {
    csrf_token: string;
    memberships: { team_id: string }[];
  };
  const teamId = identity.memberships[0].team_id;
  const origin = new URL(page.url()).origin;
  const mutation = () => ({
    Origin: origin,
    "X-CSRF-Token": identity.csrf_token,
    "Idempotency-Key": randomUUID(),
  });
  const versions = new Map<string, { id: string; environment_id: string }>();
  for (const [name] of cases) {
    const manifest = readFileSync(`../../agents/${name}/v1.yaml`, "utf8");
    const create = await page.request.post("/api/v1/agents", {
      headers: mutation(),
      data: { name, slug: name, team_id: teamId },
    });
    expect(create.status()).toBe(201);
    const agent = (await create.json()) as { id: string };
    const publish = await page.request.post(
      `/api/v1/agents/${agent.id}/versions`,
      {
        headers: { ...mutation(), "Content-Type": "application/yaml" },
        data: manifest,
      },
    );
    expect(publish.status()).toBe(201);
    versions.set(
      name,
      (await publish.json()) as { id: string; environment_id: string },
    );
  }

  async function execute(agent: string, task: string) {
    const selected = versions.get(agent);
    if (!selected) throw new Error("Published demo version is missing.");
    const response = await page.request.post("/api/v1/executions", {
      headers: mutation(),
      data: {
        team_id: teamId,
        agent_version_id: selected.id,
        environment_id: selected.environment_id,
        task,
      },
    });
    expect(response.status()).toBe(202);
    const execution = (await response.json()) as { id: string };
    await page.goto(`/executions/${execution.id}`);
    return execution.id;
  }

  const review = await browser.newContext({
    baseURL: origin,
    ignoreHTTPSErrors: true,
    recordVideo: captureDirectory ? { dir: test.info().outputDir } : undefined,
  });
  let reviewVideo: Video | null = null;
  try {
    const approver = await review.newPage();
    reviewVideo = approver.video();
    await signIn(approver, "local-approver");
    await approver
      .getByRole("combobox", { name: "Team" })
      .selectOption({ label: "Platform" });

    for (const [name, report] of cases) {
      const remediate = name === "sandbox-remediator";
      await execute(
        name,
        remediate
          ? "synthetic:approved remediation"
          : "synthetic:reference walkthrough",
      );
      if (remediate) await decide(page, approver, "Approve");
      await expect(page.locator(".page-heading .badge")).toHaveText(
        "succeeded",
        { timeout: 15_000 },
      );
      await expect(page.getByText(report, { exact: false })).toBeVisible();
      await expect(
        page.getByText("Tool dispatch", { exact: true }),
      ).toHaveCount(4);
      if (remediate) await capture(page, "approved-remediation.png");
      console.log(
        `${name}: two synthetic tools completed and a report was returned.`,
      );
    }

    await execute("incident-investigator", "synthetic:forbidden resource");
    await expect(
      page.getByText("resource out of scope", { exact: true }),
    ).toBeVisible({ timeout: 15_000 });
    await expect(
      page.getByText("Synthetic request was denied.", { exact: false }),
    ).toBeVisible();
    await expect(page.getByText("Tool dispatch", { exact: true })).toHaveCount(
      2,
    );

    const rejected = await execute(
      "sandbox-remediator",
      "synthetic:rejected remediation",
    );
    await decide(page, approver, "Reject");
    await expect(
      page.getByText("Synthetic request was denied.", { exact: false }),
    ).toBeVisible();
    await expect(page.getByText("Tool dispatch", { exact: true })).toHaveCount(
      2,
    );
    const audit = await page.request.get(
      `/api/v1/audit/events?team_id=${teamId}&execution_id=${rejected}`,
    );
    expect(audit.ok()).toBeTruthy();
    const record = (await audit.json()) as { data: { action: string }[] };
    expect(
      record.data.some((event) => event.action === "approval.rejected"),
    ).toBeTruthy();
    await capture(page, "rejected-remediation.png");
    console.log(
      "Verified the forbidden-resource denial, rejected remediation, and committed audit event.",
    );
  } finally {
    await review.close();
    if (captureDirectory && reviewVideo) {
      await reviewVideo.saveAs(join(captureDirectory, "approver.webm"));
      await reviewVideo.delete();
    }
  }
});

async function decide(
  execution: Page,
  approver: Page,
  action: "Approve" | "Reject",
) {
  await expect(execution.locator(".page-heading .badge")).toHaveText(
    "waiting approval",
    { timeout: 15_000 },
  );
  await approver.goto("/approvals");
  await approver
    .getByRole("link", { name: "aws.ec2.reboot_instance", exact: true })
    .click();
  await approver.getByRole("button", { name: action, exact: true }).click();
  await approver
    .getByRole("dialog")
    .getByLabel("Reason")
    .fill(`Synthetic demo ${action.toLowerCase()}`);
  await approver
    .getByRole("button", {
      name: action === "Approve" ? "Confirm approval" : "Confirm rejection",
    })
    .click();
  await expect(approver.locator(".page-heading .badge")).toHaveText(
    action === "Approve" ? /approved|consumed/ : "rejected",
  );
}

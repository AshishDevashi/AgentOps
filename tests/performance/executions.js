import http from "k6/http";
import { check, sleep } from "k6";
import { Rate, Trend } from "k6/metrics";
import exec from "k6/execution";

const config = JSON.parse(open(__ENV.AGENTOPS_BENCHMARK_FIXTURE));
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(config.origin)) {
  throw new Error("The benchmark accepts only its disposable loopback origin.");
}
const completed = new Trend("execution_completion_ms", true);
const failed = new Rate("execution_failure");

export const options = {
  scenarios: {
    controlled: {
      executor: "constant-vus",
      vus: config.users.length,
      duration: __ENV.AGENTOPS_BENCHMARK_DURATION || "10m",
      gracefulStop: "30s",
    },
  },
  discardResponseBodies: false,
  summaryTrendStats: ["count", "min", "med", "p(95)", "p(99)", "max"],
  thresholds: { http_req_duration: ["p(95)<300"], execution_failure: ["rate<0.01"] },
};

function idempotencyKey(worker, cycle) {
  const suffix = ((BigInt(worker) << 32n) | BigInt(cycle)).toString(16);
  return `01234567-0000-4000-8000-${suffix.padStart(12, "0")}`;
}

export default function () {
  const fixture = config.users[exec.vu.idInTest - 1];
  const headers = {
    Origin: config.csrfOrigin,
    Cookie: `${config.sessionCookie}=${fixture.session}`,
    "X-CSRF-Token": fixture.csrf,
    "Content-Type": "application/json",
    "Idempotency-Key": idempotencyKey(exec.vu.idInTest, exec.vu.iterationInScenario),
  };
  const start = Date.now();
  const route = config.origin + "/api/v1/executions";
  const response = http.post(route, JSON.stringify(fixture.body), {
    headers, tags: { name: "submit" }, timeout: "8s", redirects: 0,
  });
  if (!check(response, { "submission accepted": (item) => item.status === 202 })) {
    failed.add(true);
    sleep(2);
    return;
  }
  const id = response.json("id");
  let outcome;
  for (let attempt = 0; attempt < 12; attempt++) {
    sleep(2);
    const result = http.get(`${route}/${id}`, {
      headers, tags: { name: "status" }, timeout: "8s", redirects: 0,
    });
    if (result.status !== 200) break;
    const state = result.json("state");
    if (["SUCCEEDED", "FAILED", "CANCELLED", "TIMED_OUT", "NEEDS_RECONCILIATION"].includes(state)) {
      outcome = state;
      break;
    }
  }
  failed.add(outcome !== "SUCCEEDED");
  if (outcome === "SUCCEEDED") completed.add(Date.now() - start);
  sleep(1);
}

export function handleSummary(data) {
  return { [__ENV.AGENTOPS_BENCHMARK_SUMMARY]: JSON.stringify(data, null, 2) };
}

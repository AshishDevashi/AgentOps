import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

export type Schema = components["schemas"];
export const api = createClient<paths>({ baseUrl: "" });

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export function loaded<T>(result: {
  data?: T;
  error?: unknown;
  response: Response;
}): T {
  if (!result.response.ok || result.data === undefined) {
    throw new ApiError(result.response.status, errorMessage(result.error));
  }
  return result.data;
}

function errorMessage(error: unknown) {
  if (
    error &&
    typeof error === "object" &&
    "detail" in error &&
    typeof error.detail === "string"
  ) {
    return error.detail;
  }
  return "The request could not be completed.";
}

export function writeHeaders(csrf: string, revision?: number) {
  return {
    "X-CSRF-Token": csrf,
    "Idempotency-Key": crypto.randomUUID(),
    ...(revision !== undefined ? { "If-Match": String(revision) } : {}),
  };
}

export function guardedWrite(csrf: string, revision: number) {
  return {
    headers: { "X-CSRF-Token": csrf },
    params: {
      header: {
        "Idempotency-Key": crypto.randomUUID(),
        "If-Match": String(revision),
      },
    },
  };
}

async function sendManifest(
  id: string,
  manifest: string,
  csrf: string,
  preview: boolean,
) {
  const route = `/api/v1/agents/${encodeURIComponent(id)}/versions${preview ? "/preview" : ""}`;
  const response = await fetch(route, {
    method: "POST",
    credentials: "same-origin",
    headers: { ...writeHeaders(csrf), "Content-Type": "application/yaml" },
    body: manifest,
  });
  const body: unknown = await response.json();
  if (!response.ok) {
    throw new ApiError(response.status, errorMessage(body));
  }
  return body;
}

export async function previewVersion(
  id: string,
  manifest: string,
  csrf: string,
) {
  const result = await sendManifest(id, manifest, csrf, true);
  if (
    !result ||
    typeof result !== "object" ||
    !("digest" in result) ||
    typeof result.digest !== "string"
  ) {
    throw new ApiError(502, "Manifest preview is unavailable.");
  }
  return result.digest;
}

export async function publishVersion(
  id: string,
  manifest: string,
  csrf: string,
) {
  await sendManifest(id, manifest, csrf, false);
}

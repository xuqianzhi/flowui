// Typed HTTP client for the canvas API. Paths, params, bodies and responses
// are all checked against the generated contract.
import createClient from "openapi-fetch";
import { authHeader, signedOutByServer } from "../auth";
import { EDIT_SESSION, lockLostByServer } from "../store/session";
import type { paths } from "./schema";
import type { ErrorResponse } from "./types";

/** The API origin. The dev server will proxy /api, so same-origin by default. */
export const API_BASE = "";

export const api = createClient<paths>({ baseUrl: API_BASE });

// The guided demo (showcase/) answers requests in the browser instead of
// the API. What it doesn't do is refused, and for a change (not a read)
// `onBlocked` is told: it asks the visitor to sign up.
export interface Demo {
  handle(method: string, url: URL, body: unknown): Promise<Response | null>;
  onBlocked(): void;
}

let demo: Demo | null = null;

export function setDemo(value: Demo | null) {
  demo = value;
}

export const inDemo = () => demo !== null;

// Set by store/billing.ts: what to do after a request that may have changed
// the balance, and when one is refused for lack of credits or by the plan.
export const billingHooks = {
  spent: () => {},
  outOfCredits: (_error: ErrorResponse["error"]) => {},
};

const SPENDS = /\/(generate|run|ai-edit|cancel)$/;

async function answerInDemo(active: Demo, method: string, url: string, body: unknown) {
  const answer = await active.handle(method, new URL(url, location.origin), body);
  if (answer) return answer;
  if (method !== "GET") active.onBlocked();
  const refusal: ErrorResponse = {
    error: { code: "forbidden", message: "Sign up to do this.", context: {} },
  };
  return new Response(JSON.stringify(refusal), {
    status: 403,
    headers: { "Content-Type": "application/json" },
  });
}

async function jsonBody(request: Request): Promise<unknown> {
  try {
    return await request.clone().json();
  } catch {
    return null;
  }
}

// Every request carries the sign-in and this tab's edit session (see
// store/session.ts); a 401 means the sign-in is gone (back to sign-in), and
// a 409 "project_locked" that someone else now holds the open project.
api.use({
  async onRequest({ request }) {
    if (demo) return answerInDemo(demo, request.method, request.url, await jsonBody(request));
    const header = await authHeader();
    if (header) request.headers.set("Authorization", header);
    request.headers.set("X-Edit-Session", EDIT_SESSION);
    request.headers.set("X-FlowUI-References", "2");
    return request;
  },
  async onResponse({ request, response }) {
    if (response.status === 401) signedOutByServer();
    if (response.status === 402 || response.status === 403) {
      // Null: not the API's own error (a proxy's page, say).
      const body = (await response
        .clone()
        .json()
        .catch(() => null)) as ErrorResponse | null;
      if (body?.error && (response.status === 402 || body.error.code === "plan_limit")) {
        billingHooks.outOfCredits(body.error);
      }
    }
    if (request.method === "POST" && SPENDS.test(new URL(request.url).pathname)) {
      billingHooks.spent();
    }
    if (response.status === 409) await noticeLock(response);
    return response;
  },
});

async function noticeLock(response: Response) {
  try {
    const body = (await response.clone().json()) as ErrorResponse;
    if (body.error.code === "project_locked") lockLostByServer(body.error.context);
  } catch {
    // not an error body
  }
}

/** `fetch` with the sign-in, for requests openapi-fetch doesn't make
    (multipart uploads). */
export async function authedFetch(url: string, init: RequestInit = {}): Promise<Response> {
  if (demo) return answerInDemo(demo, init.method ?? "GET", url, null);
  const headers = new Headers(init.headers);
  const header = await authHeader();
  if (header) headers.set("Authorization", header);
  headers.set("X-Edit-Session", EDIT_SESSION);
  const response = await fetch(url, { ...init, headers });
  if (response.status === 401) signedOutByServer();
  if (response.status === 409) await noticeLock(response);
  return response;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly body: ErrorResponse,
  ) {
    super(body.error.message);
  }
  get code() {
    return this.body.error.code;
  }
}

/** Unwrap an openapi-fetch result: return data, or throw ApiError. */
export function unwrap<T>(result: { data?: T; error?: unknown; response: Response }): T {
  if (result.error !== undefined) {
    throw new ApiError(result.response.status, result.error as ErrorResponse);
  }
  return result.data as T;
}

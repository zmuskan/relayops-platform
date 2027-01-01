import createClient from "openapi-fetch";

import { ApiError, codeOf } from "./errors";
import type { paths } from "./schema";

// A call-time lookup of fetch, so that tests can replace it.
export const client = createClient<paths>({
  baseUrl: new URL("/api", window.location.origin).href,
  fetch: (request) => fetch(request),
});

interface Result<T> {
  data?: T;
  error?: unknown;
  response: Response;
}

/** The one place where a request becomes data or an `ApiError`. */
export async function unwrap<T>(request: Promise<Result<T>>): Promise<T> {
  let result: Result<T>;
  try {
    result = await request;
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "no_answer");
  }
  if (!result.response.ok || result.data === undefined) {
    throw new ApiError(result.response.status, codeOf(result.error));
  }
  return result.data;
}

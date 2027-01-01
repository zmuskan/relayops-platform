import { http, HttpResponse } from "msw";
import { expect, it } from "vitest";

import { API, server } from "../test/server";
import { client, unwrap } from "./client";
import { ApiError, describeError } from "./errors";

const fail = async (response: () => Response) => {
  server.use(http.get(`${API}/staff`, response));
  const error = await unwrap(client.GET("/staff")).catch((e: unknown) => e);
  expect(error).toBeInstanceOf(ApiError);
  return error as ApiError;
};

it("turns a known refusal into plain words", async () => {
  const error = await fail(() =>
    HttpResponse.json({ detail: "needs_supervisor" }, { status: 403 }),
  );
  expect(error).toMatchObject({ status: 403, code: "needs_supervisor", outcomeUnknown: false });
  expect(error.message).toMatch(/needs a supervisor/);
});

it("does not show a validation list or a server's error page", async () => {
  const invalid = await fail(() => HttpResponse.json({ detail: [{ msg: "x" }] }, { status: 422 }));
  expect(invalid.message).toBe("The server did not accept these values.");
  const broken = await fail(() => new HttpResponse("<h1>Traceback</h1>", { status: 502 }));
  expect(broken.message).not.toContain("Traceback");
  expect(broken.outcomeUnknown).toBe(true);
});

it("cannot say what happened when no answer arrived", async () => {
  const error = await fail(() => HttpResponse.error());
  expect(error).toMatchObject({ status: 0, outcomeUnknown: true });
});

it("does not pass on the text of an unexpected error", () => {
  expect(describeError(new TypeError("x is undefined"))).toBe("Something went wrong in this page.");
});

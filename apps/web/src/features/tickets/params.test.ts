import { expect, it } from "vitest";

import { ticketQuery, withParam } from "./params";

const query = (text: string) => ticketQuery(new URLSearchParams(text));

it("reads the filters from the address", () => {
  expect(query("status=open&assigned=2&q=+asha+&offset=25&sort=newest")).toEqual({
    status: "open",
    assigned_to: 2,
    q: "asha",
    offset: 25,
    sort: "newest",
    limit: 25,
  });
});

it("ignores values it does not know", () => {
  expect(query("status=toString&priority=urgent&assigned=-1&offset=1e9&sort=x")).toEqual({
    sort: "priority",
    limit: 25,
    offset: 0,
  });
});

it("goes back to the first page when a filter changes", () => {
  const next = withParam(new URLSearchParams("offset=50&status=open"), "status", "resolved");
  expect(next.toString()).toBe("status=resolved");
});

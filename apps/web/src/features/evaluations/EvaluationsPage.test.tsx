import { screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { expect, it } from "vitest";

import { open } from "../../test/render";
import { API, server } from "../../test/server";

it("says what has not been evaluated", async () => {
  server.use(http.get(`${API}/evaluations`, () => HttpResponse.json({ evaluations: [] })));
  open("/evaluations");
  expect(await screen.findByText(/The agent has not been evaluated/)).toBeVisible();
});

it("explains a report the server cannot read", async () => {
  server.use(http.get(`${API}/evaluations`, () => new HttpResponse(null, { status: 500 })));
  open("/evaluations");
  expect(await screen.findByRole("alert")).toHaveTextContent("The server had a problem");
});

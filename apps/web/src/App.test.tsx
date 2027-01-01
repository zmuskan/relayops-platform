import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { expect, it } from "vitest";

import config from "../vite.config";
import { staff } from "./test/data";
import { open } from "./test/render";
import { API, server } from "./test/server";

it(
  "finds the staff list again after an outage, without a reload",
  { timeout: 15_000 },
  async () => {
    let down = true;
    server.use(
      http.get(`${API}/staff`, () => (down ? HttpResponse.error() : HttpResponse.json({ staff }))),
    );
    open("/approvals");
    expect(await screen.findByText("Staff list not available")).toBeInTheDocument();
    down = false;
    await waitFor(
      () => {
        expect(screen.getByRole("option", { name: "Anita Rao (supervisor)" })).toBeInTheDocument();
      },
      { timeout: 8_000 },
    );
  },
);

it("starts a new screen at its top for keyboard users", async () => {
  const user = open("/approvals");
  expect(screen.getByRole("main")).not.toHaveFocus();
  await user.click(screen.getByRole("link", { name: "Evaluations" }));
  expect(screen.getByRole("main")).toHaveFocus();
});

it("lets no other local page read the API through the web server", () => {
  expect(config.server?.cors).toBe(false);
  expect(config.preview?.cors).toBe(false);
});

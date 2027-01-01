import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { expect, it } from "vitest";

import type { OperationsSummary } from "../../api/types";
import { emptySummary } from "../../test/data";
import { open } from "../../test/render";
import { API, server } from "../../test/server";

function operations(summary: Partial<OperationsSummary> = {}) {
  server.use(
    http.get(`${API}/operations/summary`, () => HttpResponse.json({ ...emptySummary, ...summary })),
    http.get(`${API}/runs`, () => HttpResponse.json({ runs: [], total: 0 })),
  );
}

it("shows no numbers when no run was recorded", async () => {
  operations();
  open("/operations");
  expect(await screen.findByText(/No run started in this time/)).toBeVisible();
  expect(screen.getByText("No run matches.")).toBeVisible();
  expect(screen.queryByText("Completed", { selector: "dt" })).not.toBeInTheDocument();
});

it("says that a time was not measured instead of showing zero", async () => {
  operations({ total_runs: 1, runs_by_status: { running: 1 } });
  open("/operations");
  expect(await screen.findAllByText("nothing measured")).toHaveLength(2);
  expect(screen.queryByText("0 ms")).not.toBeInTheDocument();
});

it("does not call an unknown cost free", async () => {
  const usage = { runs: 1, input_tokens: 900, output_tokens: 50, offline_stand_in: false };
  operations({
    total_runs: 2,
    models: [
      { ...usage, model_id: "priced", cost_usd_micros: 1_500, unpriced_runs: 0 },
      { ...usage, model_id: "unpriced", cost_usd_micros: 0, unpriced_runs: 1 },
    ],
  });
  open("/operations");
  const row = async (name: string) =>
    within(await screen.findByRole("row", { name: new RegExp(name) }));
  expect((await row("^priced")).getByText("$0.001500")).toBeVisible();
  const unpriced = await row("^unpriced");
  expect(unpriced.queryByText(/\$0/)).not.toBeInTheDocument();
  expect(unpriced.getByText(/Unknown, no price set/)).toBeVisible();
});

it("counts refused and failed calls apart", async () => {
  operations({
    total_runs: 1,
    tools: [
      {
        tool: "get_transfer_details",
        calls: 9,
        refused: 2,
        failed: 1,
        duration: { samples: 7, p50_ms: 10, p95_ms: 20 },
      },
    ],
  });
  open("/operations");
  const row = await screen.findByRole("row", { name: /get_transfer_details/ });
  expect(
    within(row)
      .getAllByRole("cell")
      .map((c) => c.textContent),
  ).toEqual(["9", "2", "1", "10 ms", "20 ms"]);
});

import "@testing-library/jest-dom/vitest";

import { cleanup, configure } from "@testing-library/react";
import { afterAll, afterEach, beforeAll } from "vitest";

import { server } from "./server";

// Long enough for the one repeat of a failed read.
configure({ asyncUtilTimeout: 3_000 });

beforeAll(() => {
  // A request no test planned for is a mistake, not something to answer with a guess.
  server.listen({ onUnhandledFrame: "error" });
});
afterEach(() => {
  cleanup();
  server.resetHandlers();
});
afterAll(() => {
  server.close();
});

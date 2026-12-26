import { expect, it } from "vitest";
import { hasKnownExecutor } from "./agent";

it("uses the configured executor for tool aliases and falls back to the built-in name", () => {
  expect(hasKnownExecutor({ name: "calculator", executor_name: null })).toBe(true);
  expect(hasKnownExecutor({ name: "custom_tool", executor_name: "calculator" })).toBe(true);
  expect(hasKnownExecutor({ name: "custom_tool" })).toBe(false);
  expect(hasKnownExecutor({ name: "calculator", executor_name: "unknown" })).toBe(false);
});

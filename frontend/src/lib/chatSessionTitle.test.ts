import { expect, it } from "vitest";
import { getChatSessionTitle } from "./chatSessionTitle";

it("normalizes whitespace and keeps short first messages as the title", () => {
  expect(getChatSessionTitle("  预约   周六\n上午  ")).toBe("预约 周六 上午");
});

it("truncates long titles to 40 Unicode characters including an ellipsis", () => {
  expect(getChatSessionTitle("咖".repeat(41))).toBe(`${"咖".repeat(39)}…`);
  expect(Array.from(getChatSessionTitle("😀".repeat(41))).length).toBe(40);
});

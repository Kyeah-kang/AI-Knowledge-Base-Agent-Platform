import { expect, it } from "vitest";
import { greeting, sessionTime } from "./dashboardTime";
import { apiDate, localTime } from "./apiTime";

it("interprets timezone-free API timestamps as UTC and respects explicit offsets", () => {
  const utc = "2026-12-25T17:30:01.123Z";
  const naive = "2026-12-25T17:30:01.123000";
  expect(apiDate(naive).toISOString()).toBe(utc);
  expect(apiDate("2026-12-26T01:30:01.123+08:00").toISOString()).toBe(utc);
  expect(localTime(naive)).toBe(localTime(utc));
  expect(sessionTime(naive, new Date(utc))).toBe(sessionTime(utc, new Date(utc)));
  expect(localTime("invalid")).toBe("时间未知");
});

it.each<[number, string]>([
  [4, "晚上好"], [5, "早上好"], [11, "中午好"], [13, "下午好"], [18, "晚上好"],
])("uses the local hour %i for the dashboard greeting", (hour, expected) => {
  expect(greeting(new Date(2026, 0, 1, hour))).toBe(expected);
});

it("handles midnight and the previous calendar year without using a rolling 24 hour period", () => {
  const now = new Date(2026, 0, 1, 18, 20);
  expect(sessionTime(now.toISOString(), now)).toBe("今天 18:20");
  expect(sessionTime(new Date(2025, 11, 31, 9, 5).toISOString(), now)).toBe("昨天 09:05");
  expect(sessionTime(new Date(2025, 11, 30).toISOString(), now)).toContain("2025");
  expect(sessionTime("invalid", now)).toBe("时间未知");
});

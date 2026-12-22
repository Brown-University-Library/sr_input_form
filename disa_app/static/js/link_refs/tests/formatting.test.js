import { test, assertEqual } from "./test-runner.js";
import { parseDatabaseDate } from "../utils/formatting.js";

test("parseDatabaseDate reads researcher-log keys as UTC", () => {
  const date = parseDatabaseDate("2026-12-16_023000123456");

  assertEqual(date.toISOString(), "2026-12-16T02:30:00.123Z");
});

test("parseDatabaseDate ignores the _NNN collision suffix", () => {
  const date = parseDatabaseDate("2026-12-16_023000123456_001");

  assertEqual(date.toISOString(), "2026-12-16T02:30:00.123Z");
});

test("parseDatabaseDate rejects malformed keys", () => {
  let threw = false;
  try {
    parseDatabaseDate("16/12/2026 02:30");
  } catch (e) {
    threw = true;
  }
  assertEqual(threw, true);
});

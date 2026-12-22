import { assertEqual, test } from "./test-runner.js";
import { buildLocationUrl, parseLocation } from "../utils/location.js";

const BASE = "http://example.org/link_referents/";
const UUID = "c7bc4787-fe20-11f1-b2fe-06b236b1f289";

test("location URLs round-trip for every screen", () => {
  [
    { view: "select-action", personUuid: null },
    { view: "select-person", personUuid: null },
    { view: "edit-person", personUuid: null },
    { view: "edit-person", personUuid: UUID },
  ].forEach((location) => {
    const parsed = parseLocation(buildLocationUrl(BASE, location));
    assertEqual(parsed.view, location.view);
    assertEqual(parsed.personUuid, location.personUuid);
  });
});

test("the opening screen has a plain URL and drops the previous location", () => {
  assertEqual(
    buildLocationUrl(`${BASE}?view=edit-person&person=${UUID}`, {
      view: "select-action",
    }),
    BASE,
  );
});

test("unrelated query parameters are kept", () => {
  assertEqual(
    buildLocationUrl(`${BASE}?debug=1`, { view: "select-person" }),
    `${BASE}?debug=1&view=select-person`,
  );
});

test("unknown views fall back to the opening screen", () => {
  assertEqual(parseLocation(`${BASE}?view=nonsense`).view, "select-action");
  assertEqual(parseLocation(`${BASE}?view=create-person`).view, "select-action");
});

test("person UUIDs without dashes are accepted", () => {
  const href = `${BASE}?view=edit-person&person=${UUID.replaceAll("-", "")}`;
  assertEqual(parseLocation(href).personUuid, UUID);
});

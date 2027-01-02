import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  bandText,
  dateText,
  driveText,
  freezingText,
  listText,
  type PlacesData,
  routeRows,
  snowText,
  sourceText,
  tempText,
  weatherRows,
  yearlyText,
  hasTours,
} from "./places.ts";

const s = (median: number, low: number, high: number) => ({ median, low, high, centers: 5 });

test("a value has its spread, and a missing one is not known", () => {
  assert.equal(snowText(s(11.1, 5.6, 13.9)), "11.1 in (5.6 to 13.9)");
  assert.equal(snowText(s(0, 0, 0)), "0.0 in");
  assert.equal(snowText(null), "not known");
});

test("dates are only as exact as the source", () => {
  assert.equal(dateText("2026-12-31"), "Dec 31, 2026");
  assert.equal(dateText("2024-08"), "Aug 2024");
  assert.equal(dateText("2024"), "2024");
  assert.equal(yearlyText("11-01"), "Nov 1");
  const source = { title: "A", url: "https://example.com", read_on: "2026-12-31", published: null };
  assert.equal(sourceText({ ...source, opened: true }), "read on Dec 31, 2026");
  assert.match(sourceText({ ...source, opened: false }), /seen in a search result only$/);
});

test("a drive with no minutes says why, and never 0", () => {
  assert.equal(driveText(160, "close_to_the_limit"), "2 h 40 drive, close to your limit");
  assert.match(driveText(null, "road_closed"), /^Drive: the road is closed on this day/);
  assert.equal(driveText(null, undefined), "Drive: not known");
});

test("an empty list is not known, and never none", () => {
  assert.equal(listText([]), "not known");
  assert.equal(listText(["N", "NE"]), "N, NE");
  assert.match(bandText({ band: "near_treeline", low_ft: null, high_ft: null }), /not known$/);
});

test("each place of the sample has a text for each line", () => {
  // The image build has only the folder of the page.
  let data: PlacesData;
  try {
    data = JSON.parse(readFileSync("../examples/places.sample.json", "utf8")) as PlacesData;
  } catch {
    return;
  }
  for (const place of data.places) {
    for (const route of place.routes) assert.ok(routeRows(route).every(([, text]) => text));
    for (const day of place.days) {
      assert.ok(weatherRows(day.before, place.height_ft).every(([, text]) => text));
      assert.doesNotMatch(tempText(day.outside) + freezingText(day.outside), /NaN|undefined|null/);
    }
  }
});

test("no list, an empty list and an example have no tours to compare", () => {
  const list = { places: [{}] } as unknown as Parameters<typeof hasTours>[0];
  assert.equal(hasTours(list), true);
  assert.equal(hasTours(null), false);
  assert.equal(hasTours({ ...list, places: [] } as never), false);
  assert.equal(hasTours({ ...list, sample: "Sample data" } as never), false);
});

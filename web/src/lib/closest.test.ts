import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import type { Lists } from "./backcountry.ts";
import { type Answer, areasOf, type DayWeather, type FlowRoute, type Kind, type Minutes } from "./flow.ts";

// The server reads the same cases in tests/test_day_call.py. So "the closest tour that fits" of
// the answer on resort or backcountry is the closest one that the list of this page shows.
type Given = Pick<FlowRoute, "id" | "climb" | "terrain_class">;
interface Cases {
  date: string;
  places: { id: string; five_days: DayWeather[]; routes: Given[] }[];
  drives: Minutes[string];
  cases: {
    name: string;
    kind: Kind;
    limit: number | null;
    drives?: Minutes[string];
    fits: string[];
    closest: string[];
  }[];
}
const given: Cases = JSON.parse(readFileSync(new URL("./closest.cases.json", import.meta.url), "utf8"));

const routeOf = (route: Given): FlowRoute => ({
  ...route,
  name: route.id,
  trailhead: null,
  winter_access: { plowed: null, text: null },
  aspects: [],
  hazards: [],
  distance: null,
  gain: null,
  high_point: null,
  season: null,
  steepest: null,
  turn_around: null,
  sources_disagree: [],
  source_confidence: "low",
  sources: [],
  miles_up: null,
  good_for: null,
  sources_not_opened: 0,
});
const answerOf = (drives: Minutes[string]): Answer => ({
  sample: "Sample",
  server_time: given.date + "T00:00:00Z",
  days: [],
  places: given.places.map((p) => ({
    ...p,
    name: p.id,
    area: p.id,
    height_ft: 5000,
    past: null,
    routes: p.routes.map(routeOf),
  })),
  starts: [],
  drives: { town: drives },
  forecast_names: {},
});
const DAY = { ranked: [], high_or_extreme: [], not_ranked: [] } as unknown as Lists;

for (const one of given.cases)
  test("the closest tour that fits: " + one.name, () => {
    const drives = one.drives ?? given.drives;
    const wish = { kind: one.kind, town: "town", limit: one.limit, date: given.date };
    const areas = areasOf(answerOf(drives), wish, DAY);
    const found = areas.flatMap((a) =>
      a.picks.flatMap((p) => p.routes.map((r) => ({ id: p.place.id + "/" + r.id, min: p.minutes[r.id] ?? Infinity }))),
    );
    assert.deepEqual(found.map((f) => f.id).sort(), [...one.fits].sort());
    const least = Math.min(...found.map((f) => f.min));
    assert.deepEqual(
      found
        .filter((f) => f.min === least)
        .map((f) => f.id)
        .sort(),
      [...one.closest].sort(),
    );
    // The list starts with it.
    assert.equal(areas[0]?.nearest ?? null, found.length ? least : null);
  });

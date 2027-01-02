"""The five votes of a backcountry place for the cautions. Each place is made up."""

import json
import logging
import tempfile
import unittest
from dataclasses import replace
from datetime import UTC, date, timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import places_sample as sample
from fakes import FakeFetcher

from ski_planner import __main__ as main
from ski_planner import (
    config,
    facts,
    open_meteo,
    place_page,
    place_votes,
    place_weather,
    places,
    rules,
    snow,
)
from ski_planner.backcountry import cautions, check
from ski_planner.backcountry.view import Inputs, weather_of
from ski_planner.fetch import SourceError

NOW, DAY = sample.NOW, sample.DAY
FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def made_up(count):
    return [
        {
            "id": f"place-{n}",
            "name": f"Place {n}",
            "lat": 45 + n / 20,
            "lon": -121.5,
            "height_ft": 5000 + n,
            "center": "none",
            "routes": [
                {
                    "id": f"route-{n}",
                    "name": f"Route {n}",
                    "trailhead": None,
                    "source_confidence": "low",
                    "sources": [
                        {"title": "A Page", "url": "https://example.org/a", "read_on": "2026-12-31"}
                    ],
                }
            ],
        }
        for n in range(count)
    ]


def text(count=2):
    return json.dumps({"schema": 1, "places": made_up(count)})


def same(place, hour, row):
    return row


def source(change=same, only=None, fails=()):
    """The answers of the sample for any number of places, with a change."""

    def answers(url):
        parts = urlsplit(url)
        if parts.hostname != open_meteo.HOST or parts.path.startswith("/data/"):
            return sample.answers(url)
        query = parse_qs(parts.query)
        name = query["models"][0]
        if name in fails:
            return SourceError("timeout")
        count = len(query["latitude"][0].split(","))
        return sample.forecast(name, count, change if only in (None, name) else same)

    return answers


def stored(answers=None, now=NOW, count=2):
    listed = places.parse(text(count))
    found = place_weather.read_forecasts(FakeFetcher(answers or source()), listed, now)
    return json.loads(json.dumps(place_votes.collected(listed, found, now)))


def votes(answers=None, day=DAY, place="place-0"):
    return as_votes(place_votes.read(stored(answers), day)[place])


def as_votes(rows):
    """What the rules package will do with the rows."""
    return tuple(cautions.Vote(**row) for row in rows)


def codes(listed, now=NOW):
    return {c.code for c in cautions.of_weather(listed, DAY, now)}


def always(**values):
    return lambda place, hour, row: {**row, **values}


class Votes(unittest.TestCase):
    def test_all_five_centers_count_for_the_rules(self):
        found = votes()
        self.assertEqual([v.center for v in found], list(rules.CENTERS))
        self.assertTrue(cautions.weather_known(found, DAY, NOW))
        self.assertNotIn("weather_not_known", codes(found))
        self.assertEqual({v.window for v in found}, {cautions.window(DAY)})

    def test_the_snow_is_the_snow_of_the_resorts_over_the_hours_of_the_rule(self):
        listed = places.parse(text())
        series = place_weather.read_forecasts(FakeFetcher(source()), listed, NOW)["place-0"]
        for vote in votes():
            runs = [s for s in series if s.model.center == vote.center]
            sums = [snow.window_snow(s.hours, *vote.window) for s in runs]
            self.assertIn(
                (round(vote.water_mm, 4), round(vote.snow_cm, 4)),
                [(round(w, 4), round(s, 4)) for w, s in filter(None, sums)],
            )
            self.assertAlmostEqual(vote.water_mm, vote.snow_cm + vote.rain_mm, 4)
            self.assertEqual(vote.snow_cm, vote.corrected_snow_cm)

    def test_the_second_model_gives_the_vote_past_the_end_of_the_first(self):
        row = stored()[place_votes.KEY]["days"][DAY.isoformat()]["places"]["place-0"]
        self.assertEqual(row["canada"]["model"], "gem_global")
        self.assertEqual(row["noaa"]["model"], "ncep_rrfs_conus")

    def test_a_failed_center_is_null_and_then_the_weather_is_not_known(self):
        answers = source(fails=("icon_global",))
        row = stored(answers)[place_votes.KEY]["days"][DAY.isoformat()]["places"]["place-0"]
        self.assertEqual(set(row), set(rules.CENTERS))
        self.assertIsNone(row["dwd"])
        found = votes(answers)
        self.assertEqual([v.center for v in found], [c for c in rules.CENTERS if c != "dwd"])
        self.assertFalse(cautions.weather_known(found, DAY, NOW))
        self.assertIn("weather_not_known", codes(found))

    def test_a_center_with_no_wind_keeps_its_snow_and_does_not_count(self):
        change = always(wind_speed_10m=None, precipitation=1, temperature_2m=-3)
        found = votes(source(change, "ecmwf_ifs"))
        vote = next(v for v in found if v.center == "ecmwf")
        self.assertIsNone(vote.wind_kmh)
        self.assertEqual(vote.snow_cm, 82)
        self.assertFalse(cautions.weather_known(found, DAY, NOW))
        self.assertLessEqual({"weather_not_known", "much_new_snow"}, codes([vote]))

    def test_one_missing_hour_is_not_known_and_never_zero(self):
        begin, _ = cautions.window(DAY)
        gap = int((begin.astimezone(UTC) - sample.FIRST) / timedelta(hours=1)) + 5

        def change(place, hour, row):
            return {**row, "precipitation": None} if hour == gap else row

        vote = next(v for v in votes(source(change, "icon_global")) if v.center == "dwd")
        self.assertEqual((vote.snow_cm, vote.water_mm, vote.rain_mm), (None, None, None))
        self.assertIsNotNone(vote.wind_kmh)
        # The center with two models takes the other one, which is whole.
        row = stored(source(change, "ncep_rrfs_conus"))[place_votes.KEY]["days"][DAY.isoformat()]
        self.assertEqual(row["places"]["place-0"]["noaa"]["model"], "gfs_global")

    def test_a_day_past_the_end_of_a_run_has_no_vote(self):
        last = max(stored()[place_votes.KEY]["days"])
        found = votes(day=date.fromisoformat(last))
        self.assertNotIn("ukmo", {v.center for v in found})
        self.assertLess(len(found), len(rules.CENTERS))

    def test_old_weather_is_not_known(self):
        found = votes()
        for hours, known in ((11, True), (13, False)):
            self.assertEqual(
                cautions.weather_known(found, DAY, NOW + timedelta(hours=hours)), known, hours
            )

    def test_rain_is_zero_only_when_all_water_is_snow(self):
        for temperature, rain in ((0.0, 0), (0.1, 82 * 0.05), (2.0, 82)):
            change = always(precipitation=1, temperature_2m=temperature)
            for vote in votes(source(change)):
                self.assertAlmostEqual(vote.rain_mm, rain, 4)
                self.assertEqual(vote.rain_mm > 0, rain > 0)
        self.assertNotIn("rain_on_snow", codes(votes(source(always(temperature_2m=-1)))))

    def test_the_wind_and_the_cold_are_of_the_worst_hour(self):
        begin, _ = cautions.window(DAY)
        at = int((begin.astimezone(UTC) - sample.FIRST) / timedelta(hours=1)) + 9

        def change(place, hour, row):
            calm = {**row, "wind_speed_10m": 3, "temperature_2m": -2, "precipitation": 0}
            return {**calm, "wind_speed_10m": 40, "temperature_2m": -5} if hour == at else calm

        found = votes(source(change))
        self.assertEqual({(v.wind_kmh, v.coldest_c) for v in found}, {(40, -5)})
        self.assertIn("strong_wind", codes(found))

    def test_the_wind_at_the_height_of_the_place(self):
        """The higher of the two counts. With none at the height, the wind at 10 m counts alone."""
        up = [f"wind_speed_{p}hPa" for p in place_weather.LEVELS]
        calm = {"wind_speed_10m": 5, **dict.fromkeys(up, 5)}
        for values, most, count in (
            (calm, 5, False),
            ({**calm, **dict.fromkeys(up, 45)}, 45, True),
            ({**calm, "wind_speed_10m": 45}, 45, True),
            ({**calm, **dict.fromkeys(up)}, 5, False),
            ({**calm, **dict.fromkeys(up), "wind_speed_10m": 45}, 45, True),
        ):
            found = votes(source(always(**values)))
            self.assertEqual("strong_wind" in codes(found), count, values)
            self.assertEqual(max(v.wind_at_height_kmh or v.wind_kmh for v in found) >= most, True)
            # A vote is complete without it.
            self.assertNotIn("weather_not_known", codes(found))
            # One model of the sample never has it.
            number = sum(v.wind_at_height_kmh is not None for v in found)
            self.assertEqual(number, 0 if values[up[0]] is None else 4)

    def test_an_hour_with_no_wind_at_the_height_takes_nothing_from_the_others(self):
        begin, _ = cautions.window(DAY)
        at = int((begin.astimezone(UTC) - sample.FIRST) / timedelta(hours=1)) + 9
        up = [f"wind_speed_{p}hPa" for p in place_weather.LEVELS]

        def change(place, hour, row):
            wind = {at: 60, at + 1: None}.get(hour, 5)
            return {**row, "wind_speed_10m": 5, **dict.fromkeys(up, wind)}

        found = votes(source(change))
        self.assertEqual({v.wind_at_height_kmh for v in found}, {60, None})
        self.assertIn("strong_wind", codes(found))

    def test_a_file_of_the_version_before_has_no_such_wind(self):
        made = stored()
        for row in made["caution_votes"]["days"][DAY.isoformat()]["places"]["place-0"].values():
            row.pop("wind_at_height_kmh", None)
        found = as_votes(place_votes.read(made, DAY)["place-0"])
        self.assertEqual({v.wind_at_height_kmh for v in found}, {None})
        self.assertNotIn("weather_not_known", codes(found))

    def test_the_hours_are_right_when_the_clock_changes(self):
        for day, hours in ((date(2027, 3, 14), 81), (date(2027, 11, 7), 83), (DAY, 82)):
            begin, end = place_votes.window(day)
            self.assertEqual((begin, end), cautions.window(day))
            self.assertEqual({at.tzinfo for at in (begin, end)}, {UTC})
            first = begin - timedelta(hours=5)
            rows = {first + timedelta(hours=h): (1.0, -4.0, 9.0, None, None) for h in range(99)}
            self.assertEqual(place_votes.weather(rows, begin, end), (hours, hours, 0, 9, -4))

    def test_snow_and_water_are_apart(self):
        found = votes(source(always(precipitation=1, temperature_2m=1)))
        self.assertEqual({(v.snow_cm, v.water_mm, v.rain_mm) for v in found}, {(41, 82, 41)})

    def test_a_vote_names_the_run_of_the_last_hour(self):
        """After the end of a run the values are from the run before."""
        begin, end = place_votes.window(DAY)
        rows = {at: (1.0, -4.0, 9.0, None, None) for at in snow.hours_of(begin, end)}
        model = next(m for m in open_meteo.MODELS if m.center == "dwd")
        for last, run, basis in (
            (end, sample.RUN - open_meteo.RUN_STEP, facts.RUN_BEFORE),
            (end + timedelta(hours=1), sample.RUN, "stated"),
        ):
            series = place_weather.Series(model, open_meteo.Run(sample.RUN, "stated", last), rows)
            row = place_votes.of_place([series], DAY, NOW)["dwd"]
            self.assertEqual((row["run"], row["run_basis"]), (run.strftime(FORMAT), basis))


class AtLeast(unittest.TestCase):
    """The snow of the known hours, when a vote has a gap."""

    def gaps(self, **missing):
        """1 mm in each hour at -3 C. missing: the hours of the window with no value."""
        begin, _ = place_votes.window(DAY)
        first = int((begin - sample.FIRST) / timedelta(hours=1)) + 1

        def change(place, hour, row):
            out = {**row, "precipitation": 1, "temperature_2m": -3}
            return out | {k: None for k, hours in missing.items() if hour - first in hours}

        return change

    def both(self, answers):
        data = stored(answers)
        row = data[place_votes.KEY]["days"][DAY.isoformat()]["places"]["place-0"]
        return row, place_votes.read(data, DAY)["place-0"], place_votes.read_at_least(data, DAY)

    def test_one_missing_hour_keeps_the_snow_of_the_others(self):
        rows, found, least = self.both(source(self.gaps(precipitation={5}), "icon_global"))
        self.assertIsNone(rows["dwd"]["snow_cm"])
        (known,) = least["place-0"]
        self.assertEqual(
            (known["center"], known["snow_cm"], known["missing_hours"]), ("dwd", 81, 1)
        )
        self.assertFalse(place_votes.is_whole(rows))
        listed = as_votes(found)
        self.assertIsNone(next(v for v in listed if v.center == "dwd").snow_cm)
        self.assertFalse(cautions.weather_known(listed, DAY, NOW))

    def test_it_can_only_add_a_caution_for_snow(self):
        _, found, least = self.both(source(self.gaps(precipitation={5}), "icon_global"))
        vote = next(v for v in as_votes(found) if v.center == "dwd")
        before = codes([vote])
        after = codes([vote, replace(vote, snow_cm=least["place-0"][0]["snow_cm"])])
        self.assertNotIn("new_snow", before)
        self.assertEqual(after - before, {"new_snow", "much_new_snow"})
        self.assertLessEqual(before, after)
        self.assertIn("weather_not_known", after)

    def test_a_gap_in_each_value_still_keeps_the_snow(self):
        change = self.gaps(precipitation={5}, temperature_2m={6}, wind_speed_10m={7})
        rows, found, least = self.both(source(change, "icon_global"))
        self.assertEqual({rows["dwd"][name] for name in place_votes.VALUES}, {None})
        self.assertEqual([v["center"] for v in found], [c for c in rules.CENTERS if c != "dwd"])
        self.assertEqual([(v["snow_cm"], v["missing_hours"]) for v in least["place-0"]], [(80, 2)])

    def test_the_model_with_the_most_known_snow_counts(self):
        def answers(url):
            name = parse_qs(urlsplit(url).query).get("models", [""])[0]
            hours = {"ncep_rrfs_conus": set(range(70)), "gfs_global": {5}}.get(name, set())
            return source(self.gaps(precipitation=hours))(url)

        rows, _, least = self.both(answers)
        self.assertEqual(rows["noaa"]["model"], "ncep_rrfs_conus")
        self.assertEqual(rows["noaa"][place_votes.AT_LEAST]["model"], "gfs_global")
        self.assertEqual([v["snow_cm"] for v in least["place-0"]], [81])

    def test_a_whole_vote_and_a_center_with_no_hour_have_none(self):
        rows, _, least = self.both(source(self.gaps()))
        self.assertEqual(least["place-0"], ())
        self.assertFalse(any(place_votes.AT_LEAST in row for row in rows.values()))
        rows, _, least = self.both(source(self.gaps(precipitation=range(-99, 999)), "icon_global"))
        self.assertEqual(least["place-0"], ())
        rows, _, least = self.both(source(fails=("icon_global",)))
        self.assertIsNone(rows["dwd"])
        self.assertEqual(least["place-0"], ())

    def ends_early(self, late, model="icon_global", only=True, **gaps):
        """What is stored when the run of this model ends so many hours before the window."""
        listed = places.parse(text())
        found = place_weather.read_forecasts(
            FakeFetcher(source(self.gaps(**gaps), model)), listed, NOW
        )
        _, end = place_votes.window(DAY)

        def shorter(series):
            reach = end - timedelta(hours=late) - series.run.of(end)[0]
            return replace(series, model=replace(series.model, horizon=reach))

        return {
            place: [
                shorter(s) if s.model.name == model else s
                for s in series
                if not only or s.model.center != "dwd" or s.model.name == model
            ]
            for place, series in found.items()
        }

    def least_of(self, found, now=NOW):
        row = place_votes.of_place(found["place-0"], DAY, now)["dwd"]
        return row and row.get(place_votes.AT_LEAST)

    def test_a_run_that_ends_before_the_window(self):
        """Its hours in reach count, and the ones after its end are missing, also when the
        answer has a number there."""
        for late in (1, 10):
            found = self.ends_early(late)
            least = self.least_of(found)
            self.assertEqual((least["snow_cm"], least["missing_hours"]), (82 - late, late))
            row = place_votes.of_place(found["place-0"], DAY, NOW)["dwd"]
            self.assertEqual({row[name] for name in place_votes.VALUES}, {None})
            self.assertEqual(least["run"], row["run"])
        self.assertIsNone(self.least_of(self.ends_early(82)))

    def test_the_run_is_the_one_of_the_last_known_hour(self):
        """The hours after the end of a short run would be from the run before it."""
        _, end = place_votes.window(DAY)
        (one,) = [s for s in self.ends_early(10)["place-0"] if s.model.center == "dwd"]
        short = replace(one, run=replace(one.run, end=end - timedelta(hours=9)))
        self.assertLess(short.run.of(end)[0], one.run.start)
        least = self.least_of({"place-0": [short]})
        self.assertEqual(least["missing_hours"], 10)
        self.assertEqual(least["run"], place_votes.poc._time(one.run.start))

    def test_a_run_that_is_too_old_gives_nothing(self):
        for late in (0, 1):
            found = self.ends_early(late, precipitation={5})
            start = found["place-0"][-1].run
            for hours, is_in in ((24, True), (24.01, False)):
                series = [
                    replace(s, run=replace(s.run, start=NOW - timedelta(hours=hours)))
                    if s.model.center == "dwd"
                    else s
                    for s in found["place-0"]
                ]
                series = [
                    replace(s, model=replace(s.model, horizon=timedelta(days=9)))
                    if s.model.center == "dwd" and not late
                    else s
                    for s in series
                ]
                least = self.least_of({"place-0": series})
                self.assertEqual(least is not None, is_in, (late, hours, start.end))

    def test_water_and_snow_have_their_own_gaps(self):
        """Without a temperature the water of an hour is known, and its snow is not."""
        for name, missing, snow_cm, water_mm in (
            ("precipitation", {5}, 81, 81),
            ("temperature_2m", {5, 6}, 80, 82),
            ("temperature_2m", range(82), None, 82),
        ):
            row, _, least = self.both(source(self.gaps(**{name: missing}), "icon_global"))
            (part,) = least["place-0"]
            self.assertEqual((part["snow_cm"], part["water_mm"]), (snow_cm, water_mm), name)
            self.assertEqual(part["missing_hours"], len(missing))
            self.assertIsNone(row["dwd"]["snow_cm"])

    def test_the_model_that_can_give_the_most_snow_is_taken(self):
        (snowy,) = [s for s in self.ends_early(30)["place-0"] if s.model.center == "dwd"]
        warm = {at: (2, 8, *rest) for at, (_, _, *rest) in snowy.hours.items()}
        frozen = {at: (1, -9, *rest) for at, (_, _, *rest) in snowy.hours.items()}
        slush = {at: (1, 8, *rest) for at, (_, _, *rest) in snowy.hours.items()}
        for one, other, expected in (
            (warm, frozen, (52, 52)),
            (slush, frozen, (52, 52)),
            (warm, slush, (104, 0)),
        ):
            series = [replace(snowy, hours=one), replace(snowy, hours=other)]
            for order in (series, series[::-1]):
                least = self.least_of({"place-0": order})
                self.assertEqual((least["water_mm"], least["snow_cm"]), expected)

    def two_models(self, one, other, elsewhere):
        """All votes of a place where both models of one center end 30 hours before the window.
        Each of the three is the water of an hour and its temperature."""

        def filled(series, values):
            return replace(
                series, hours={at: (*values, *row[2:]) for at, row in series.hours.items()}
            )

        given = self.ends_early(30)["place-0"]
        (gappy,) = [s for s in given if s.model.center == "dwd"]
        others = [filled(s, elsewhere) for s in given if s.model.center != "dwd"]
        pair = [filled(gappy, one), filled(gappy, other)]
        for order in (pair, pair[::-1]):
            yield place_votes.of_place([*others, *order], DAY, NOW)

    def test_the_choice_knows_that_a_vote_of_another_center_is_cold(self):
        """Made up: 6 mm at -6 C in one model, 8 mm at -3 C in the other, each in 52 hours."""
        models = (6 / 52, -6), (8 / 52, -3)
        for elsewhere, water_mm, expected in (
            (-6, 8, Decimal("4.7")),
            (-4.98, 8, Decimal("4.7")),
            (-4.96, 6, None),
            (-3, 6, None),
        ):
            for rows in self.two_models(*models, (0, elsewhere)):
                with self.subTest(elsewhere=elsewhere):
                    self.assertAlmostEqual(
                        rows["dwd"][place_votes.AT_LEAST]["water_mm"], water_mm, places=1
                    )
                    day = {"from": place_votes.poc._time(place_votes.window(DAY)[0])}
                    day |= {"to": place_votes.poc._time(place_votes.window(DAY)[1])}
                    day["places"] = {"p": rows}
                    stored = {"read_at": place_votes.poc._time(NOW), "days": {DAY.isoformat(): day}}
                    data = {place_votes.KEY: stored}
                    read = weather_of(
                        place_votes.read(data, DAY), place_votes.read_at_least(data, DAY)
                    )
                    found = cautions.of_weather(read["votes"]["p"], DAY, NOW, read["at_least"]["p"])
                    values = [c.value for c in found if c.code == "new_snow"]
                    self.assertEqual(values, [expected] if expected else [])

    def test_a_cold_vote_with_a_gap_of_its_own_counts_in_the_choice(self):
        """One center is dry at -6 C and has no water for one hour. All others are at -3 C."""
        given = self.ends_early(30)["place-0"]
        cold = next(s.model.center for s in given if s.model.center != "dwd")
        begin, _ = place_votes.window(DAY)
        for coldest, water_mm in ((-6, 104), (-3, 52)):

            def hours(s, water, at_c, missing=None):
                rows = {at: (water, at_c, *row[2:]) for at, row in s.hours.items()}
                if missing:
                    rows[missing] = (None, *rows[missing][1:])
                return replace(s, hours=rows)

            (gappy,) = [s for s in given if s.model.center == "dwd"]
            hole = begin + timedelta(hours=5)
            others = [
                hours(s, 0, coldest, hole) if s.model.center == cold else hours(s, 0, -3)
                for s in given
                if s.model.center != "dwd"
            ]
            # As plain snow the first model has more. As cold water the second one has.
            pair = [hours(gappy, 1, -3), hours(gappy, 2, 8)]
            for order in (pair, pair[::-1]):
                rows = place_votes.of_place([*others, *order], DAY, NOW)
                self.assertIsNone(rows[cold]["water_mm"])
                self.assertEqual(rows[cold]["coldest_c"], coldest)
                self.assertEqual(rows["dwd"][place_votes.AT_LEAST]["water_mm"], water_mm)

    def test_cold_water_counts_more_than_plain_snow_in_the_choice(self):
        """1.2 mm at -3 C is more snow, and 1 mm at -6 C counts for more."""
        for rows in self.two_models((1.2, -3), (1, -6), (0, -3)):
            self.assertEqual(rows["dwd"][place_votes.AT_LEAST]["water_mm"], 52)

    def test_a_model_that_hides_its_temperature_may_be_cold_in_the_choice(self):
        """1 mm with no temperature counts as cold water, and that is more than 1.2 mm at -3 C."""
        for rows in self.two_models((1.2, -3), (1, None), (0, -3)):
            least = rows["dwd"][place_votes.AT_LEAST]
            self.assertEqual((least["water_mm"], least["coldest_c"]), (52, None))

    def test_the_coldest_hour_is_one_with_water(self):
        (one,) = [s for s in self.ends_early(30)["place-0"] if s.model.center == "dwd"]
        first = min(one.hours)
        last = max(at for at in one.hours if one.reaches(at, NOW))

        def coldest(change):
            rows = {at: (1, 3, *rest) for at, (_, _, *rest) in one.hours.items()}
            for at in rows:
                rows[at] = (*change(at), *rows[at][2:])
            return self.least_of({"place-0": [replace(one, hours=rows)]})["coldest_c"]

        begin = place_votes.window(DAY)[0] + 3 * timedelta(hours=1)
        self.assertLess(first, begin)
        self.assertLess(begin, last)
        for odd, expected in (
            ((1, 3), 3),
            ((1, -7), -7),
            ((None, -7), 3),  # its water is not in the sum
            ((1, None), None),
            ((0, None), 3),  # no water, so its temperature says nothing
        ):
            self.assertEqual(
                coldest(lambda at, odd=odd: odd if at == begin else (1, 3)), expected, odd
            )

    def test_the_choice_has_the_numbers_of_the_rules(self):
        self.assertEqual(place_votes.COLD_SNOW_CM_PER_MM, cautions.COLD_SNOW_CM_PER_MM)
        limit = cautions.NUMBERS["cold"].limit
        self.assertEqual(place_votes.COLD_BELOW_F, float(limit) + 0.05)

    def test_a_stored_row_without_water(self):
        data = stored(source(self.gaps(precipitation={5}), "icon_global"))
        row = data[place_votes.KEY]["days"][DAY.isoformat()]["places"]["place-0"]["dwd"]
        row[place_votes.AT_LEAST].pop("water_mm")
        (part,) = place_votes.read_at_least(data, DAY)["place-0"]
        self.assertEqual((part["snow_cm"], part["water_mm"]), (81, None))

    def test_no_known_hour_is_never_zero(self):
        begin, end = place_votes.window(DAY)
        series = self.ends_early(0)["place-0"][0]
        for hours in ({}, {begin + timedelta(hours=1): (None, -3)}):
            part = place_votes.known(replace(series, hours=hours), begin, end, NOW)
            self.assertIsNone(part)

    def test_a_sum_that_cannot_be_read_is_missing(self):
        for change in (
            {"snow_cm": None, "water_mm": None},
            {"water_mm": -1},
            {"snow_cm": -1},
            {"snow_cm": "much"},
            {"run": "now"},
            {"missing_hours": -1},
        ):
            data = stored(source(self.gaps(precipitation={5}), "icon_global"))
            row = data[place_votes.KEY]["days"][DAY.isoformat()]["places"]["place-0"]["dwd"]
            row[place_votes.AT_LEAST].update(change)
            self.assertEqual(place_votes.read_at_least(data, DAY)["place-0"], (), change)


class Reader(unittest.TestCase):
    def test_no_votes_in_the_file_is_no_place(self):
        for data in ({}, {place_votes.KEY: None}, {place_votes.KEY: {"days": {}}}):
            self.assertEqual(place_votes.read(data, DAY), {})
        self.assertEqual(place_votes.read(stored(), DAY + timedelta(days=99)), {})

    def test_a_vote_that_cannot_be_read_is_missing(self):
        for change in ({"run": "yesterday"}, {"run": "2026-12-30T12:00:00"}, {"run": None}):
            data = stored()
            row = data[place_votes.KEY]["days"][DAY.isoformat()]["places"]["place-0"]
            row["ecmwf"].update(change)
            del row["dwd"]["rain_mm"]
            found = place_votes.read(data, DAY)
            good = [v["center"] for v in found["place-0"]]
            self.assertEqual(good, ["noaa", "canada", "ukmo"])
            self.assertEqual(len(found["place-1"]), 5)

    def test_the_rules_and_their_check_take_the_votes(self):
        found = place_votes.read(stored(), DAY)
        given = Inputs(votes={place: as_votes(rows) for place, rows in found.items()})
        self.assertEqual(set(given.votes), {"place-0", "place-1"})
        for rows in given.votes.values():
            self.assertTrue(cautions.weather_known(rows, DAY, NOW))
            self.assertTrue(check._weather_is_complete(rows, DAY, NOW))

    def test_the_module_does_not_know_the_rules(self):
        """What is stored must not depend on the avalanche part."""
        code = Path(place_votes.__file__).read_text(encoding="utf-8")
        self.assertNotIn("import backcountry", code)
        self.assertNotIn(".backcountry", code)


class Step(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.list = self.folder / "list.json"
        self.list.write_text(text(3), encoding="utf-8")

    def update(self, extra=None):
        fetcher = FakeFetcher(source())
        newest = place_weather.Newest(lambda _: None, extra)
        said = newest.update(fetcher, self.list, self.folder, NOW)
        data = json.loads((self.folder / place_weather.FILE).read_text(encoding="utf-8"))
        return said, data, fetcher.urls

    def test_the_votes_of_a_full_list_need_no_call_more(self):
        self.list.write_text(text(places.MAX_PLACES), encoding="utf-8")
        _, without, before = self.update()
        said, data, after = self.update(place_votes.collected)
        self.assertEqual((said, before), ("written", after))
        self.assertNotIn(place_votes.KEY, without)
        found = data.pop(place_votes.KEY)
        self.assertEqual(data, without)
        self.assertEqual(len(found["days"][DAY.isoformat()]["places"]), places.MAX_PLACES)

    def test_a_fault_of_the_votes_leaves_the_weather(self):
        broken = mock.Mock(side_effect=ValueError("place-7"))
        with self.assertLogs(place_weather.log, "ERROR") as log:
            said, data, _ = self.update(broken)
        self.assertEqual(said, "written")
        self.assertNotIn(place_votes.KEY, data)
        self.assertNotIn("place-7", " ".join(log.output))

    def test_a_broken_place_costs_only_its_own_votes(self):
        listed = places.parse(text(3))
        found = place_weather.read_forecasts(FakeFetcher(source()), listed, NOW)
        good = place_votes.collected(listed, found, NOW)
        begin, _ = place_votes.window(DAY)
        bad = {at: ("place-1",) * 5 for at in found["place-1"][0].hours}
        self.assertIn(begin, bad)
        found["place-1"] = [replace(s, hours=bad) for s in found["place-1"]]
        with self.assertLogs(place_votes.log, "ERROR") as log:
            data = place_votes.collected(listed, found, NOW)
        for day, part in data[place_votes.KEY]["days"].items():
            want = good[place_votes.KEY]["days"][day]["places"]
            self.assertEqual(part["places"]["place-1"], dict.fromkeys(rules.CENTERS))
            for place in ("place-0", "place-2"):
                self.assertEqual(part["places"][place], want[place])
        self.assertEqual(len(log.output), 1)
        self.assertIn("1 of 3 places", log.output[0])
        self.assertNotIn("place-", log.output[0])
        self.assertEqual(place_votes.read(data, DAY)["place-1"], ())

    def test_the_log_names_no_place_with_a_fault(self):
        """The text of a KeyError is the name of the place."""
        listed = places.parse(text(3))
        found = place_weather.read_forecasts(FakeFetcher(source()), listed, NOW)
        del found["place-1"]
        with self.assertLogs(place_votes.log, "ERROR") as log:
            place_votes.collected(listed, found, NOW)
        self.assertIn("KeyError", log.output[0])
        said = "".join(logging.Formatter().format(r) for r in log.records)
        self.assertNotIn("place-1", said)

    def test_the_number_in_the_log_is_the_places_with_all_five(self):
        def change(place, hour, row):
            return {**row, "wind_speed_10m": None} if place == 1 else row

        listed = places.parse(text(3))
        found = place_weather.read_forecasts(
            FakeFetcher(source(change, "icon_global")), listed, NOW
        )
        with self.assertLogs(place_votes.log, "INFO") as log:
            place_votes.collected(listed, found, NOW)
        # The last day is past the end of two runs.
        self.assertEqual(log.records[0].args, ([2, 2, 2, 2, 2, 2, 0], 3))

    def test_the_log_has_numbers_and_no_name(self):
        with self.assertLogs(place_votes.log, "INFO") as log:
            self.update(place_votes.collected)
        self.assertIn("of 3 places", " ".join(log.output))
        self.assertNotIn("place-", " ".join(log.output))

    def test_the_page_never_gets_the_votes(self):
        self.update(place_votes.collected)
        self.assertNotIn(place_votes.KEY, place_page.load(self.folder, NOW))

    def test_the_command_makes_them_only_with_the_setting(self):
        for value, want in ((None, False), ("", False), ("true", False), ("on", True)):
            env = {"RESULTS_DIR": str(self.folder), "PLACES_FILE": str(self.list)}
            settings = config.load(env if value is None else {**env, "PLACE_VOTES": value})
            with (
                mock.patch.object(main, "Fetcher", return_value=FakeFetcher(source())),
                mock.patch.object(main, "datetime", mock.Mock(now=lambda _: NOW)),
                mock.patch.object(main.poc, "run", return_value={"votes": ["ecmwf"]}),
                mock.patch.object(main.signal, "signal"),
                mock.patch("builtins.print"),
                mock.patch.object(place_weather, "PAUSE", timedelta(0)),
            ):
                self.assertEqual(main.run_poc(settings), 0)
            data = json.loads((self.folder / place_weather.FILE).read_text(encoding="utf-8"))
            self.assertEqual(place_votes.KEY in data, want, value)


if __name__ == "__main__":
    unittest.main()

import { ArrowLeft, Clock, CloudOff } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { DaySummary } from "@/components/day-summary";
import { Lines, Out, Reason, Soft } from "@/components/detail";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { Unread, Warnings } from "@/components/warnings";
import { CENTERS, type Results, type Start } from "@/lib/api";
import {
  askPlaceDrives,
  bandText,
  driveState,
  driveText,
  type Place,
  type PlaceDrives,
  type PlacesData,
  type Route,
  routeRows,
  snowText,
  sourceText,
  weatherRows,
  yearlyText,
} from "@/lib/places";
import { ago, CENTER_NAMES, clock, dayNumber, feet, hasTop, inches, longDay, ratingsMissing, weekday } from "@/lib/words";

/** The drives of this day. Null while they are on their way, and when there are none. */
function useDrives(run: string, day: string | null, starts: Start[]) {
  const [drives, setDrives] = useState<PlaceDrives | null>(null);
  const [failed, setFailed] = useState(false);
  const question = JSON.stringify([run, day, starts.map((s) => [s.lat, s.lon, s.limit_min])]);
  useEffect(() => {
    setDrives(null);
    setFailed(false);
    if (!day || !starts.length) return;
    const stop = new AbortController();
    askPlaceDrives(day, starts, stop.signal).then(setDrives, () => {
      if (!stop.signal.aborted) setFailed(true);
    });
    return () => stop.abort();
    // The question holds the day and the starts.
  }, [question]);
  return { drives, failed };
}

function RouteDetail(props: { place: Place; route: Route; drives: PlaceDrives | null; starts: Start[]; wait: string }) {
  const { place, route, drives, starts } = props;
  const end = drives?.ends[place.id]?.[route.id];
  const state = (i: number) => drives?.drives[i]?.state[place.id]?.[route.id];
  const minutes = drives?.drives[0]?.minutes?.[place.id]?.[route.id];
  const { closures, text } = route.winter_access;
  return (
    <Reason
      head={route.name}
      text={drives ? driveText(minutes, state(0)) : props.wait}
      label={"Sources: " + route.source_confidence + " confidence"}
      source={
        <>
          {route.sources.map((s) => (
            <div key={s.url + s.title}>
              <Out url={s.url}>{s.title}</Out>
              <Soft>{sourceText(s)}</Soft>
            </div>
          ))}
          {route.sources_disagree.length > 0 && (
            <div>
              <h4 className="font-bold">Where the sources differ</h4>
              {route.sources_disagree.map((t) => (
                <p key={t}>{t}</p>
              ))}
            </div>
          )}
        </>
      }
    >
      {end?.name && (
        <p>
          The drive ends at {end.name}.{end.stand_in && " " + end.stand_in + "."}
          {end.road_to_trailhead_closed && " The road to the trailhead is closed on this day."}
        </p>
      )}
      {drives && starts.length > 1 && (
        <Lines
          rows={starts
            .slice(0, drives.drives.length)
            .map((s, i) => [i + 1 + ". " + s.name, driveState(state(i))])}
        />
      )}
      <section>
        <h4 className="font-bold">Hazards that the sources name</h4>
        {route.hazards.length ? (
          <ul className="grid list-disc gap-1 pl-5">
            {route.hazards.map((t) => (
              <li key={t}>{t}</li>
            ))}
          </ul>
        ) : (
          <p>not known</p>
        )}
      </section>
      <section>
        <h4 className="font-bold">Road in winter</h4>
        <p>{text ?? "not known"}</p>
        {closures.map((c) => (
          <div key={c.name + c.from}>
            <p>
              {c.name}: closed from {yearlyText(c.from)} to {yearlyText(c.until)}, each year.
            </p>
            <Out url={c.url} />
          </div>
        ))}
      </section>
      <Lines rows={routeRows(route)} />
      <section>
        <h4 className="font-bold">Heights of the route</h4>
        {route.elevation_bands.length ? (
          route.elevation_bands.map((b) => <p key={b.band}>{bandText(b)}</p>)
        ) : (
          <p>not known</p>
        )}
      </section>
    </Reason>
  );
}

function PlaceCard(props: {
  place: Place;
  day: string;
  run: string;
  source: string;
  now: number;
  tooOld: boolean;
  drives: PlaceDrives | null;
  starts: Start[];
  wait: string;
}) {
  const { place, day } = props;
  const today = place.days.find((d) => d.date === day);
  const recent = place.recent;
  return (
    <article aria-label={place.name} className="rounded-2xl border px-4 pt-4 pb-1">
      <h2 className="flex items-baseline justify-between gap-3 text-xl font-extrabold tracking-tight">
        {place.name}
        <span className="shrink-0 text-sm font-medium text-muted-foreground">
          {feet(place.height_ft)}
        </span>
      </h2>
      {!props.tooOld && (
        <div className="mt-3 grid gap-2 text-sm">
          <h3 className="text-[13px] font-bold">24 hours to 7 AM</h3>
          {today ? <Lines rows={weatherRows(today.before, place.height_ft)} /> : <p>not known</p>}
        </div>
      )}
      {/* Always in sight, on each place, next to the weather. */}
      <div className="mt-3 rounded-xl bg-muted px-3.5 py-2.5 text-sm">
        <p className="font-semibold">{place.avalanche_text}</p>
        {place.avalanche_center && (
          <div className="mt-2">
            <Out url={place.avalanche_center.url}>{place.avalanche_center.name}</Out>
          </div>
        )}
      </div>
      <div className="mt-2">
        {!props.tooOld && (
          <Reason
            head="More weather"
            text="The day itself, the last 3 days, and each forecast"
            source={
              <>
                <Lines rows={[["Forecasts read", clock(props.run) + ", " + ago(props.run, props.now)]]} />
                <p>{props.source}</p>
                {Object.entries(place.model_urls).map(([model, url]) => (
                  <Out key={model} url={url}>
                    {model}
                  </Out>
                ))}
                {place.station && <Out url={place.station.url}>{place.station.name}</Out>}
              </>
            }
          >
            <section className="grid gap-1.5">
              <h4 className="font-bold">7 AM to 5 PM</h4>
              {today ? <Lines rows={weatherRows(today.outside, place.height_ft)} /> : <p>not known</p>}
            </section>
            <section className="grid gap-1.5">
              <h4 className="font-bold">New snow to 7 AM, by each forecast</h4>
              <Lines
                rows={CENTERS.map((c) => {
                  const vote = today?.before.votes[c];
                  return [CENTER_NAMES[c].long, vote ? inches(vote.snow_in) + " in" : "not known"];
                })}
              />
            </section>
            <section className="grid gap-1.5">
              <h4 className="font-bold">The last 3 days</h4>
              {recent ? (
                <>
                  <Lines rows={weatherRows(recent.all, place.height_ft)} />
                  <Lines
                    rows={recent.days.map((d) => [
                      longDay(d.date) + ", at the snow station",
                      d.station_snow_in === null ? "not known" : inches(d.station_snow_in) + " in",
                    ])}
                  />
                  <Soft>
                    The snow station measures. All else is from the forecasts, which give{" "}
                    {snowText(recent.all.snow_in)} for these days.
                  </Soft>
                </>
              ) : (
                <p>not known</p>
              )}
            </section>
          </Reason>
        )}
        {place.routes.map((route) => (
          <RouteDetail
            key={route.id}
            place={place}
            route={route}
            drives={props.drives}
            starts={props.starts}
            wait={props.wait}
          />
        ))}
      </div>
    </article>
  );
}

/** Weather for the backcountry places, in the order of the list. It picks nothing. */
export function Places(props: {
  data: PlacesData;
  starts: Start[];
  now: number;
  /** The results that the page has, for the avalanche warnings. */
  results: Results | null;
  wrongClock: boolean;
  /** With a wrong clock: the days whose answer had a rating that is or may be High. */
  hiddenHigh: string[];
  /** They could not be loaded, or they are from this time and no new ones came. */
  failed: boolean;
  since: number | null;
  onRetry(): void;
  links: { name: string; url: string }[];
  names: Record<string, string>;
  onBack(): void;
}) {
  const { data, starts, now } = props;
  const days = data.places[0]?.days.map((d) => d.date) ?? [];
  const [asked, setDay] = useState<string | null>(null);
  const day = asked && days.includes(asked) ? asked : (days[0] ?? null);
  const hours = (now - Date.parse(data.run_at)) / 3600000;
  const tooOld = !(hours <= data.too_old_after_hours);
  const { drives, failed } = useDrives(data.run_at, tooOld ? null : day, starts);
  const ratings = props.results?.days ?? [];
  const choose = (next: string) => {
    // The warning comes in above the days, so the top has to be in sight.
    if (hasTop(ratings.find((d) => d.date === next)?.summary)) scrollTo(0, 0);
    setDay(next);
  };
  // With no day to choose, each day has its ratings.
  const rated = ratings.filter((d) => tooOld || !day || d.date === day);
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    scrollTo(0, 0);
    title.current?.focus({ preventScroll: true });
  }, []);
  const wait = !starts.length
    ? "Add your start on the first page to see the drive"
    : failed || tooOld
      ? "Drive: not known"
      : "Asking for the drive";
  return (
    <main className="mx-auto grid max-w-2xl content-start gap-5 px-5 pt-[max(1rem,env(safe-area-inset-top))] pb-[max(2rem,env(safe-area-inset-bottom))]">
      <header>
        <button
          type="button"
          onClick={props.onBack}
          className="-ml-2 flex min-h-11 items-center gap-1.5 rounded-xl px-2 text-sm font-semibold text-blue outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          <ArrowLeft aria-hidden="true" className="size-4" />
          Back to the resorts
        </button>
        <div className="mt-1 flex items-start justify-between gap-3">
          <h1
            ref={title}
            tabIndex={-1}
            className="text-[2.15rem] leading-[1.03] font-extrabold tracking-[-0.03em] outline-none"
          >
            Backcountry weather
          </h1>
          <Badge variant="outline" className="mt-1.5 text-muted-foreground">
            Test version
          </Badge>
        </div>
        <Warnings
          className="mt-4"
          days={rated}
          names={props.names}
          now={now}
          missing={ratingsMissing(props.results, tooOld || !day ? [] : [day])}
          wrongClock={props.wrongClock}
          hiddenHigh={props.hiddenHigh}
          links={props.links}
          data={props.results}
        />
        {(props.failed || props.since) && (
          <div className="mt-4">
            <Unread since={props.since} onRetry={props.failed ? props.onRetry : undefined} />
          </div>
        )}
        <p className="mt-3 text-base font-bold">{data.call}</p>
        <ul className="mt-2 grid list-disc gap-1 pl-5 text-sm leading-snug text-muted-foreground">
          {data.notice.map((t) => (
            <li key={t}>{t}</li>
          ))}
        </ul>
      </header>
      {hours > data.old_after_hours && (
        <Alert className="border-border bg-muted">
          {tooOld ? <CloudOff /> : <Clock />}
          <AlertTitle>{tooOld ? "The forecasts are too old" : "These forecasts are old"}</AlertTitle>
          <AlertDescription>
            We read them {ago(data.run_at, now)}.{tooOld && " So this page shows no weather now."}
          </AlertDescription>
        </Alert>
      )}
      {!tooOld && day && (
        <ToggleGroup
          type="single"
          value={day}
          onValueChange={(v) => v && choose(v)}
          aria-label="Day"
          className="w-full rounded-[1.25rem] bg-muted p-1"
        >
          {days.map((d) => (
            <ToggleGroupItem
              key={d}
              value={d}
              aria-label={longDay(d)}
              className="grid h-13 min-w-0 flex-1 content-center justify-items-center gap-0 rounded-2xl! px-0 text-xs font-medium text-foreground hover:bg-background hover:text-foreground data-[state=on]:bg-primary data-[state=on]:text-primary-foreground"
            >
              <span>{weekday(d)}</span>
              <span className="text-[17px] leading-5 font-bold">{dayNumber(d)}</span>
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
      )}
      {/* All that is not a warning: the other ratings, and which places have none, and why. */}
      {rated.map((d) => (
        <DaySummary
          key={d.date}
          title="Avalanche ratings"
          date={d.date}
          day={longDay(d.date)}
          summary={d.summary}
          names={props.names}
          now={now}
          opened
        />
      ))}
      {day &&
        data.places.map((place) => (
          <PlaceCard
            key={place.id}
            place={place}
            day={day}
            run={data.run_at}
            source={data.source}
            now={now}
            tooOld={tooOld}
            drives={drives?.date === day ? drives : null}
            starts={starts}
            wait={wait}
          />
        ))}
      <footer className="grid gap-1 text-[13px] leading-snug text-muted-foreground">
        <p>
          Weather: {data.source}, read {clock(data.run_at)}.
        </p>
        {drives?.notice.map((t) => (
          <p key={t}>{t}</p>
        ))}
        {drives && drives.closed_passes.length > 0 && (
          <p>Closed in winter: {drives.closed_passes.map((c) => c.name).join(", ")}.</p>
        )}
      </footer>
    </main>
  );
}

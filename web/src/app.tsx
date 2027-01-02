import { Clock, CloudOff, RefreshCw } from "lucide-react";
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { Credits } from "@/components/credits";
import { DayPicker } from "@/components/day-picker";
import { DaySummary } from "@/components/day-summary";
import { MountainView } from "@/components/mountain-view";
import { PickPanel } from "@/components/pick-panel";
import { Places } from "@/components/places";
import { RunList } from "@/components/run-list";
import { Starts } from "@/components/starts";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ResortAsk } from "@/components/resort-ask";
import { ResortList } from "@/components/resort-list";
import { Band, BODY, CantDecide, Column, SCREEN, type Side } from "@/components/sides";
import { useOpened } from "@/components/use-opened";
import { hasSample, useAddress } from "@/components/use-backcountry";
import { goTo, useDayOpen } from "@/components/use-decide";
import { usePlaces, usePlacesOpen } from "@/components/use-places";
import { useMountain } from "@/components/use-mountain";
import { Unread, Warnings } from "@/components/warnings";
import { hasTours } from "@/lib/places";
import type { Call, Row } from "@/lib/api";
import { HOME, type Wish } from "@/lib/flow";
import { usePlanner } from "@/lib/planner";
import {
  ageOf,
  ago,
  hasTop,
  known,
  longDay,
  NO_PICK,
  officialLinks,
  ratingsMissing,
  WORTH_IN,
} from "@/lib/words";
import type { Choice } from "@/scene/scene";

// Loaded on demand: visitors without the tag never fetch this code.
const Backcountry = lazy(() => import("@/components/backcountry"));
const Decide = lazy(() => import("@/components/decide"));

// With no start there is no pick, and the page shows a mountain that has a map.
const FIRST_MAP = "crystal-mountain";

/** The resort of the page: the pick, or else the one with the most new snow, or the nearest. */
function shownResort(call: Call | null, rows: Row[] | undefined): string | null {
  if (!rows) return null;
  if (call?.pick) return call.pick;
  if (!call) return rows.some((r) => r.id === FIRST_MAP) ? FIRST_MAP : (rows[0]?.id ?? null);
  // Under half an inch the order of the snow says nothing, so take the nearest.
  const fits = call.ranking.filter((r) => !r.removed).map((r) => r.id);
  const list = rows.filter((r) => fits.includes(r.id));
  const snowy = (list.length ? list : rows)
    .filter((r) => known(r.median_in) && r.median_in >= WORTH_IN)
    .sort((a, b) => (b.median_in ?? 0) - (a.median_in ?? 0));
  const minutes = call.drives[0]?.minutes ?? {};
  const near = rows
    .filter((r) => known(minutes[r.id]))
    .sort((a, b) => (minutes[a.id] ?? 0) - (minutes[b.id] ?? 0));
  return (snowy[0] ?? near[0] ?? rows[0])?.id ?? null;
}

export function App() {
  const plan = usePlanner();
  const { data, day, call, now } = plan;
  const [choice, setChoice] = useState<Choice | null>(null);
  const top = useRef<HTMLDivElement>(null);
  const column = useRef<HTMLElement>(null);
  const [asked, setOpened] = useOpened();
  const { places, state: placesState, retry: readPlacesAgain } = usePlaces();
  const [placesOpen, openPlaces] = usePlacesOpen();
  // Needs the tag of the server as well as the address.
  const [flowAt, openFlow] = useAddress();
  const sampleOpen = flowAt !== null && hasSample();
  const decide = useDayOpen();
  const [wish, setWish] = useState<Partial<Wish>>({});
  const age = data ? ageOf(data, now) : "new";
  const rows = data?.days.find((d) => d.date === day)?.resorts;
  const names = useMemo(
    () => Object.fromEntries((data?.resorts ?? []).map((r) => [r.id, r.name])),
    [data],
  );
  // The summary can name a backcountry place too.
  const spots = useMemo(
    () => ({ ...Object.fromEntries((places?.places ?? []).map((p) => [p.id, p.name])), ...names }),
    [places, names],
  );
  const links = useMemo(
    () => officialLinks((places?.places ?? []).map((p) => p.avalanche_center), data),
    [places, data],
  );
  const waits = plan.busy && !call;
  const id = waits ? null : shownResort(age === "too_old" ? null : call, rows);
  // The mountain of before stays while the next answer is on its way.
  const last = useRef<string | null>(null);
  if (id) last.current = id;
  // An address can hold a name that is no resort.
  const opened = data?.resorts.some((r) => r.id === asked) ? asked : null;
  const shown = opened ?? id ?? last.current;
  const map = useMountain(shown);
  const land = map.state === "ready" ? map.land : null;
  const resort = data?.resorts.find((r) => r.id === shown);
  const row = rows?.find((r) => r.id === shown);

  useEffect(() => setChoice(null), [shown]);
  useEffect(() => {
    const name = names[opened ?? call?.pick ?? ""];
    const head = decide.isOpen
      ? "Resort or backcountry?"
      : sampleOpen
        ? "Backcountry, sample data"
        : placesOpen && places
          ? "Backcountry weather"
          : name;
    document.title = head ? head + " | Ski planner" : "Ski planner";
  }, [call, names, opened, placesOpen, places, sampleOpen, decide.isOpen]);
  const up = () => {
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    top.current?.scrollIntoView({ block: "start", behavior: still ? "auto" : "smooth" });
  };
  // The column scrolls by itself on a desk, and a warning at its top has to be in sight.
  const warn = (date: string | null) => {
    if (hasTop(data?.days.find((d) => d.date === date)?.summary)) column.current?.scrollTo(0, 0);
  };
  const open = (next: string | null) => {
    setOpened(next);
    warn(day);
    up();
  };

  const toSide = (side: Side) => {
    if (side === "backcountry") return hasSample() ? openFlow(HOME) : openPlaces(true);
    // The switch leads to the first screen of its side, also from a resort that is open.
    return placesOpen ? openPlaces(false) : open(null);
  };

  // With no list of tours there is nothing to compare, so the way in is not there. The same holds while
  // the list loads and when it never came.
  const cantDecide = (hasSample() || hasTours(places) || placesState) && <CantDecide day={day} onOpen={() => goTo("#day")} />;
  if (decide.isOpen)
    return (
      <Suspense fallback={null}>
        <Decide
          link={decide.settings}
          plan={plan}
          asked={wish}
          onAsked={setWish}
          onSide={(side) => goTo(side === "resorts" ? "" : hasSample() ? "#backcountry" : "#places")}
        />
      </Suspense>
    );
  if (sampleOpen)
    return (
      <Suspense fallback={null}>
        <Backcountry address={flowAt} onGo={openFlow} asked={wish} onAsked={setWish} onDecide={() => goTo("#day")} />
      </Suspense>
    );
  if (placesOpen)
    return (
      <>
        <Band side="backcountry" onSide={toSide}>
          {cantDecide}
        </Band>
        {!places && (
          <main className="mx-auto max-w-2xl px-5 pt-8">
            {placesState === "read" && (
              <>
                <h1 className="text-[2rem] leading-tight font-extrabold tracking-[-0.03em]">Nothing here yet</h1>
                <p className="mt-2 text-[17px] leading-snug text-muted-foreground">
                  This side has no backcountry places yet. The resorts are on the other side.
                </p>
              </>
            )}
            {placesState === "failed" && (
              <div role="alert" className="grid justify-items-start gap-3">
                <CloudOff aria-hidden="true" />
                <h1 className="text-[2rem] leading-tight font-extrabold tracking-[-0.03em]">No answer</h1>
                <p className="text-[17px] leading-snug">We could not load the backcountry places.</p>
                <Button onClick={readPlacesAgain} className="min-h-11">
                  Try again
                </Button>
              </div>
            )}
            {placesState === "loading" && (
              <div role="status" aria-label="Loading" className="grid gap-3">
                <Skeleton className="h-9 w-3/4" />
                <Skeleton className="h-5 w-full" />
                <Skeleton className="h-28 w-full" />
              </div>
            )}
          </main>
        )}
        {places && (
          <Places
            data={places}
            starts={plan.starts}
            now={now}
            results={data}
            wrongClock={plan.wrongClock}
            hiddenHigh={plan.hiddenHigh}
            failed={plan.failed}
            since={plan.since}
            onRetry={plan.retry}
            links={links}
            names={spots}
          />
        )}
      </>
    );
  // With old weather there is no day to choose, so each day has its ratings.
  const rated = data?.days.filter((d) => age === "too_old" || d.date === day) ?? [];
  const choose = (next: string) => {
    warn(next);
    plan.setDay(next);
  };
  const yourDrive = (
    <section aria-label="Your drive" className={plan.starts.length ? "border-t pt-4" : ""}>
      <Starts starts={plan.starts} onStarts={plan.setStarts} />
    </section>
  );
  return (
    <div className={SCREEN} ref={top}>
      <Band side="resorts" onSide={toSide}>
        <ResortAsk starts={plan.starts} onStarts={plan.setStarts} />
        {data && day && age !== "too_old" && <DayPicker days={data.days} day={day} onDay={choose} />}
        {cantDecide}
      </Band>
      <div className={BODY}>
        <div className="relative lg:h-full">
          <MountainView
            name={resort?.name ?? null}
            named={opened !== null || (call?.pick === shown && plan.starts.length > 0)}
            map={map}
            idle={plan.failed && !shown}
            choice={choice}
            onChoose={setChoice}
          />
        </div>
        <Column of={column} className="grid content-start gap-5">
          <Warnings
            days={rated}
            names={spots}
            now={now}
            missing={ratingsMissing(data, rated.map((d) => d.date))}
            wrongClock={plan.wrongClock}
            hiddenHigh={plan.hiddenHigh}
            links={links}
            data={data}
          />
          {plan.since && <Unread since={plan.since} />}
          {data && age === "old" && (
            <Alert className="border-amber-600/30 bg-amber-50 text-amber-950">
              <Clock />
              <AlertTitle>These forecasts are old</AlertTitle>
              <AlertDescription className="text-amber-950/85">
                We read them {ago(data.run_at, now)}. The next read is late, so look again later.
              </AlertDescription>
            </Alert>
          )}

          {plan.failed ? (
            <Message
              icon={<CloudOff />}
              head="No forecast yet"
              text="Our server gave no forecast. The first read may still run, or you have no connection."
              onRetry={plan.retry}
            />
          ) : !data || !day ? (
            <Loading />
          ) : age === "too_old" ? (
            <>
              <Message
                icon={<Clock />}
                head={NO_PICK.forecasts_too_old[0]}
                text={"We read them " + ago(data.run_at, now) + ". " + NO_PICK.forecasts_too_old[1]}
                onRetry={plan.retry}
              />
              {/* The avalanche ratings have their own times, so old weather does not hide them. */}
              {data.days.map((d) => (
                <DaySummary
                  key={d.date}
                  date={d.date}
                  summary={d.summary}
                  names={spots}
                  now={now}
                  day={longDay(d.date)}
                />
              ))}
            </>
          ) : (
            <>
              {opened && resort && row && (!plan.starts.length || plan.noAnswer) ? (
                <PickPanel
                  data={data}
                  day={day}
                  resort={resort}
                  row={row}
                  call={null}
                  opened
                  onBack={() => open(null)}
                  busy={false}
                  now={now}
                  names={names}
                  starts={plan.starts}
                />
              ) : !plan.starts.length ? (
                <header>
                  <h1 className="text-[2.15rem] leading-[1.03] font-extrabold tracking-[-0.03em]">
                    Where do you start?
                  </h1>
                  <p className="mt-2 text-[15px] text-muted-foreground">
                    We compare the new snow at {data.resorts.length} resorts with your drive.
                  </p>
                </header>
              ) : plan.noAnswer ? (
                <Message
                  icon={<CloudOff />}
                  head="No answer"
                  text="The server could not compare the resorts. Your day and your start are still here."
                  onRetry={plan.retry}
                />
              ) : call && resort && row ? (
                <PickPanel
                  data={data}
                  day={day}
                  resort={resort}
                  row={row}
                  call={call}
                  opened={opened !== null}
                  onBack={() => open(null)}
                  busy={plan.busy}
                  now={now}
                  names={names}
                  starts={plan.starts}
                />
              ) : (
                <Loading />
              )}
              <DaySummary
                key={day}
                date={day}
                summary={data.days.find((d) => d.date === day)?.summary}
                names={spots}
                now={now}
                opened={opened !== null}
              />
              {/* With no start yet, this is the first thing to do. */}
              {!plan.starts.length && yourDrive}
              {rows && (
                <ResortList
                  resorts={data.resorts}
                  rows={rows}
                  call={plan.starts.length ? call : null}
                  shown={shown}
                  start={plan.starts[0] ?? null}
                  many={plan.starts.length > 1}
                  onOpen={open}
                />
              )}
              {plan.starts.length > 0 && yourDrive}
            </>
          )}

          {land && (
            <>
              <RunList
                land={land}
                choice={choice}
                onChoose={(c) => {
                  setChoice(c);
                  up();
                }}
              />
              <Credits about={land.about} />
            </>
          )}
        </Column>
      </div>
    </div>
  );
}

function Message(props: { icon: React.ReactNode; head: string; text: string; onRetry(): void }) {
  return (
    <div role="alert" className="grid justify-items-start gap-3 py-2">
      <span className="grid size-12 place-items-center rounded-2xl bg-muted text-muted-foreground [&_svg]:size-6">
        {props.icon}
      </span>
      <h1 className="text-[1.75rem] leading-tight font-extrabold tracking-[-0.02em]">
        {props.head}
      </h1>
      <p className="text-[15px] text-muted-foreground">{props.text}</p>
      <Button className="h-11 rounded-xl px-5" onClick={props.onRetry}>
        <RefreshCw />
        Try again
      </Button>
    </div>
  );
}

function Loading() {
  return (
    <div role="status" className="grid gap-4">
      <span className="sr-only">Reading the forecasts</span>
      <Skeleton className="h-4 w-44" />
      <Skeleton className="h-9 w-64" />
      <Skeleton className="h-10 w-full" />
      <div className="grid grid-cols-3 gap-3">
        <Skeleton className="h-14" />
        <Skeleton className="h-14" />
        <Skeleton className="h-14" />
      </div>
      <div className="grid h-25 grid-cols-5 items-end gap-2">
        {[60, 92, 48, 34, 70].map((h) => (
          <Skeleton key={h} style={{ height: h + "%" }} />
        ))}
      </div>
    </div>
  );
}

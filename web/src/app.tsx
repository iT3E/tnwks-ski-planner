import { ArrowLeft, ChevronRight, Clock, CloudOff, RefreshCw } from "lucide-react";
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { Credits } from "@/components/credits";
import { DayPicker } from "@/components/day-picker";
import { DaySummary } from "@/components/day-summary";
import { MountainView } from "@/components/mountain-view";
import { OneScreen } from "@/components/one-screen";
import { PickPanel } from "@/components/pick-panel";
import { Places } from "@/components/places";
import { RunList } from "@/components/run-list";
import { Starts } from "@/components/starts";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ResortList } from "@/components/resort-list";
import { useChosen, useDetails, useOpened } from "@/components/use-opened";
import { hasSample, useAddress } from "@/components/use-backcountry";
import { usePlaces, usePlacesOpen } from "@/components/use-places";
import { useMountain } from "@/components/use-mountain";
import { Unread, Warnings } from "@/components/warnings";
import type { Call, Row } from "@/lib/api";
import { HOME } from "@/lib/flow";
import { DETAILS, setHome } from "@/lib/home";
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
  const [hasDetails, openDetails] = useDetails();
  const [wanted, setChosen] = useChosen();
  const places = usePlaces();
  const [placesOpen, openPlaces] = usePlacesOpen();
  // Needs the tag of the server as well as the address.
  const [flowAt, openFlow] = useAddress();
  const sampleOpen = flowAt !== null && hasSample();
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
  const chosen = data?.resorts.some((r) => r.id === wanted) ? wanted : null;
  const shown = opened ?? id ?? last.current;
  const isOne = !hasDetails && asked === null;
  // The one screen loads its own mountain.
  const map = useMountain(isOne ? null : shown);
  const land = map.state === "ready" ? map.land : null;
  const resort = data?.resorts.find((r) => r.id === shown);
  const row = rows?.find((r) => r.id === shown);

  useEffect(() => setChoice(null), [shown]);
  useEffect(() => {
    const name = names[opened ?? (isOne ? chosen : null) ?? call?.pick ?? ""];
    const head = sampleOpen
      ? "Backcountry, sample data"
      : placesOpen && places
        ? "Backcountry weather"
        : name;
    document.title = head ? head + " | Ski planner" : "Ski planner";
  }, [call, names, opened, isOne, chosen, placesOpen, places, sampleOpen]);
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

  if (sampleOpen)
    return (
      <Suspense fallback={null}>
        <Backcountry address={flowAt} onGo={openFlow} />
      </Suspense>
    );
  if (placesOpen && places)
    return (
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
        onBack={() => openPlaces(false)}
      />
    );
  setHome(isOne ? "" : DETAILS);
  if (isOne) {
    return (
      <OneScreen
        plan={plan}
        names={names}
        spots={spots}
        links={links}
        chosen={chosen}
        onChoose={setChosen}
        fallback={id}
        onDetails={() => (chosen ? setOpened(chosen) : openDetails(true))}
        onBackcountry={
          hasSample() ? () => openFlow(HOME) : places ? () => openPlaces(true) : null
        }
      />
    );
  }
  // With old weather there is no day to choose, so each day has its ratings.
  const rated = data?.days.filter((d) => age === "too_old" || d.date === day) ?? [];
  const choose = (next: string) => {
    warn(next);
    plan.setDay(next);
  };
  return (
    <div className="lg:grid lg:h-dvh lg:grid-cols-[minmax(0,1fr)_27.5rem]">
      <div ref={top} className="relative lg:h-dvh">
        <MountainView
          name={resort?.name ?? null}
          named={opened !== null || (call?.pick === shown && plan.starts.length > 0)}
          map={map}
          idle={plan.failed && !shown}
          choice={choice}
          onChoose={setChoice}
        />
        {data && day && age !== "too_old" && (
          <DayPicker days={data.days} day={day} onDay={choose} />
        )}
      </div>
      <main
        ref={column}
        data-column
        className="relative z-10 -mt-6 grid content-start gap-5 rounded-t-[1.75rem] bg-background px-5 pt-5 pb-[max(2rem,env(safe-area-inset-bottom))] lg:mt-0 lg:h-dvh lg:overflow-y-auto lg:rounded-none lg:border-l lg:px-7 lg:pt-7"
      >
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
            <section aria-label="Your drive" className={plan.starts.length ? "border-t pt-4" : ""}>
              <Starts starts={plan.starts} onStarts={plan.setStarts} />
            </section>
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
            {hasSample() && (
              <button
                type="button"
                onClick={() => openFlow(HOME)}
                className="flex min-h-14 items-center justify-between gap-3 rounded-xl bg-muted px-3.5 py-2.5 text-left outline-none hover:bg-accent focus-visible:ring-3 focus-visible:ring-ring/50"
              >
                <span>
                  <span className="block text-[15px] font-bold">Backcountry</span>
                  <span className="block text-[13px] text-muted-foreground">
                    Sample data, not real conditions
                  </span>
                </span>
                <ChevronRight aria-hidden="true" className="size-4 shrink-0 text-muted-foreground" />
              </button>
            )}
            {places && (
              <button
                type="button"
                onClick={() => openPlaces(true)}
                className="flex min-h-14 items-center justify-between gap-3 rounded-xl bg-muted px-3.5 py-2.5 text-left outline-none hover:bg-accent focus-visible:ring-3 focus-visible:ring-ring/50"
              >
                <span>
                  <span className="block text-[15px] font-bold">Backcountry weather</span>
                  <span className="block text-[13px] text-muted-foreground">
                    Weather only, with the link to the official forecast
                  </span>
                </span>
                <ChevronRight aria-hidden="true" className="size-4 shrink-0 text-muted-foreground" />
              </button>
            )}
          </>
        )}

        <button
          type="button"
          onClick={() => {
            setHome("");
            if (asked) setChosen(asked);
            else openDetails(false);
          }}
          className="flex min-h-11 items-center gap-1.5 justify-self-start rounded-xl text-sm font-semibold text-blue outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          <ArrowLeft aria-hidden="true" className="size-4" />
          Back to the mountain
        </button>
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
      </main>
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

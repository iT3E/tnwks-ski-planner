import { Mountain } from "lucide-react";
import { lazy, type ReactNode, type Ref, Suspense, useState } from "react";
import { AvalancheHead, AvalancheTab } from "@/components/backcountry-place";
import { Out, Soft } from "@/components/detail";
import { PlaceWarning, Unbroken } from "@/components/flow-parts";
import { DayBars, ForecastPart, forecastLine, pastLine, PastPart } from "@/components/flow-weather";
import { GroundNote, LineSample } from "@/components/route-lines";
import { Timed } from "@/components/timed";
import { BODY, Column, Section } from "@/components/sides";
import type { SpotMountainProps } from "@/components/spot-mountain";
import { Badge } from "@/components/ui/badge";
import { useMountain } from "@/components/use-mountain";
import mountain from "@/assets/made-up-mountain.png";
import { type Lists, sentence, type Spot, warningOf } from "@/lib/backcountry";
import {
  climbText,
  closureText,
  type FlowRoute,
  gustText,
  milesText,
  type Pick,
  SECTION_OF,
  snowOn,
  snowText,
  spread,
  type Tab,
  tripText,
} from "@/lib/flow";
import { cn } from "@/lib/utils";
import { feet } from "@/lib/words";
import { groundSources, isSketch, ROUTE_COLORS, type Route } from "@/scene/pack";

/** One of the four numbers on top of a spot. */
function Big({ name, value, note }: { name: string; value: string; note?: string }) {
  return (
    <div className="flex flex-col-reverse justify-end">
      <dt className="text-[15px] leading-snug text-muted-foreground">
        {name}
        {note && ", " + note}
      </dt>
      <dd className="text-[27px] leading-[1.1] font-bold tracking-[-0.02em]">
        <Unbroken text={value} />
      </dd>
    </div>
  );
}

const Bullets = ({ list }: { list: string[] }) => (
  <ul className="grid gap-1">
    {list.map((t) => (
      <li key={t} className="flex gap-2">
        <span aria-hidden="true" className="mt-[0.55em] size-1 shrink-0 rounded-full bg-foreground" />
        <span>{t}</span>
      </li>
    ))}
  </ul>
);

/** One fact of the notes. What the sources do not say is "Not known", and never left out. */
function Fact({ name, children }: { name: string; children: ReactNode }) {
  const isEmpty = children === null || children === undefined || children === "" || children === false;
  return (
    <div className="grid gap-0.5 border-t py-2.5 first:border-t-0">
      <dt className="text-[15px] text-muted-foreground">{name}</dt>
      <dd className="text-[17px] leading-snug">
        {isEmpty ? <span className="text-muted-foreground">Not known</span> : children}
      </dd>
    </div>
  );
}

const SHORT: Record<string, string> = {
  simple: "simple terrain",
  challenging: "challenging terrain",
  complex: "complex terrain",
};
function routeLine(route: FlowRoute, minutes: number | null | undefined): string {
  const name = route.terrain_class?.class;
  return [
    "Climb " + climbText([route]),
    milesText(route),
    (name && SHORT[name]) || "terrain not known",
    "drive " + tripText(spread([minutes])),
  ]
    .filter(Boolean)
    .join(", ");
}

const Facts = ({ children }: { children: ReactNode }) => <dl>{children}</dl>;

/** All routes of the spot. The list and the lines on the map are one choice. */
function Routes(props: {
  pick: Pick;
  drawn: Route[];
  /** Its notes stand under the list. */
  route: FlowRoute;
  /** The one that stands out on the map, or null. */
  chosen: string | null;
  onChoose(id: string | null): void;
}) {
  const { pick, drawn, route, chosen } = props;
  const fits = new Set(pick.routes.map((r) => r.id));
  const routes = inLine(pick);
  return (
    <section data-section="route" className="border-t py-4">
      <h2 className="text-[21px] leading-tight font-bold tracking-tight">
        {routes.length > 1 ? "Pick a route" : "The route"}
      </h2>
      <div role="group" aria-label="Routes" className="mt-2.5 grid gap-2.5">
        {routes.map((r) => {
          const at = drawn.findIndex((d) => d.id === r.id);
          const line = drawn[at];
          return (
            <button
              key={r.id}
              type="button"
              data-route={r.id}
              aria-pressed={r.id === chosen}
              onClick={() => props.onChoose(r.id === chosen ? null : r.id)}
              className={cn(
                "flex min-h-15.5 items-center gap-3 rounded-[0.9rem] border-2 px-3.5 py-3 text-left outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring",
                r.id === chosen && "border-foreground",
              )}
            >
              {line && <LineSample color={ROUTE_COLORS[at % ROUTE_COLORS.length] ?? ""} isSketch={isSketch(line)} />}
              <span className="flex-1">
                <span className="block text-[17px] leading-snug font-bold">{r.name}</span>
                <span className="mt-0.5 block text-[15px] leading-snug text-muted-foreground">
                  <Timed text={routeLine(r, pick.minutes[r.id])} />
                  {line && isSketch(line) && ". Our sketch"}
                </span>
              </span>
              {fits.has(r.id) && <Badge className="shrink-0 text-sm">Fits</Badge>}
            </button>
          );
        })}
      </div>
      <div data-route-notes aria-live="polite" className="mt-4">
        <h3 className="text-lg leading-tight font-bold">{route.name}</h3>
        <Facts>
          <Fact name="Watch out for">{route.hazards.length > 0 && <Bullets list={route.hazards} />}</Fact>
          <Fact name="Turn around">{route.turn_around}</Fact>
        </Facts>
      </div>
      <Soft>
        “Fits” is about the kind of day and the drive. It says nothing about the snow, and it is no
        permission to go.
      </Soft>
    </section>
  );
}

function GettingThere({ route }: { route: FlowRoute }) {
  const start = route.trailhead;
  const access = route.winter_access;
  const plowed = access.plowed === null ? null : access.plowed ? "Plowed." : "Not plowed.";
  return (
    <Facts>
      <Fact name="Start">{start && start.name + (start.stand_in ? ". " + start.stand_in : "")}</Fact>
      <Fact name="Winter access">{access.text || plowed}</Fact>
      {!!access.closures?.length && (
        <Fact name="Closed roads">
          {access.closures.map((c) => (
            <div key={c.name + c.from}>
              {closureText(c)}. <Out url={c.url}>Source</Out>
            </div>
          ))}
        </Fact>
      )}
    </Facts>
  );
}

function AllNotes({ route }: { route: FlowRoute }) {
  const measured = route.climb?.from === "measured" ? "measured on our line" : "from the sources";
  const gaps = route.sources_not_opened;
  return (
    <Facts>
      <Fact name="Good for">{route.good_for}</Fact>
      <Fact name="Climb">{route.climb && feet(route.climb.ft) + ", " + measured}</Fact>
      <Fact name="Distance">{route.distance}</Fact>
      <Fact name="High point">{route.high_point}</Fact>
      <Fact name="Season">{route.season}</Fact>
      {route.sources_disagree.length > 0 && (
        <Fact name="The sources disagree">
          <Bullets list={route.sources_disagree} />
        </Fact>
      )}
      <Fact name="How sure the notes are">{route.source_confidence}</Fact>
      <Fact name="Sources">
        <div className="grid gap-0.5">
          {route.sources
            .filter((s) => s.opened)
            .map((s) => (
              <div key={s.url + s.title}>
                <Out url={s.url}>{s.title}</Out>
              </div>
            ))}
          {gaps > 0 && <p className="text-[15px] text-muted-foreground">{gaps} more that we could not open</p>}
        </div>
      </Fact>
    </Facts>
  );
}

// Only a person who opens a spot loads the view and its data.
const SpotMountain = lazy(() => import("@/components/spot-mountain").catch(() => ({ default: NotLoaded })));
const NotLoaded = (_props: SpotMountainProps) => <p className="p-5">The map did not load. Try again later.</p>;

/** The routes that fit come first. */
function inLine(pick: Pick): FlowRoute[] {
  const fits = new Set(pick.routes.map((r) => r.id));
  return [...pick.place.routes].sort((a, b) => Number(fits.has(b.id)) - Number(fits.has(a.id)));
}

/** It never gives the level: that stands below it, beside its credit. */
function avalancheLine(spot: Spot | null): string {
  if (!spot) return sentence("No avalanche data for this place");
  if (warningOf(spot)) return "Read this part first";
  return spot.published ? "The published danger, and our own notes" : "No rating to show for this day";
}

function thereLine(route: FlowRoute): string {
  const closed = route.winter_access.closures?.length ?? 0;
  const start = route.trailhead?.name ?? "Start not known";
  return closed ? start + ", " + closed + (closed === 1 ? " closed road" : " closed roads") : start;
}

function notesLine(route: FlowRoute): string {
  const count = route.sources.filter((s) => s.opened).length + route.sources_not_opened;
  return count + (count === 1 ? " source" : " sources") + " for " + route.name;
}

/** One spot: the mountain, four numbers, then one question after the other. */
export function SpotScreen(props: {
  pick: Pick;
  land: string | null;
  day: Lists;
  date: string;
  tab: Tab;
  /** The name of the start. */
  town: string;
  names: Record<string, string>;
  top: ReactNode;
  column: Ref<HTMLElement>;
}) {
  const { pick, day, date, land } = props;
  const { place, spot, trip } = pick;
  const { fresh, gust } = snowOn(place, date);
  const map = useMountain(land ? place.id : null, land ?? undefined);
  const [isDrawn, setDrawn] = useState(false);
  const [asked, setAsked] = useState<string | null>(null);
  // With a tap beside all lines none stands out. The notes of the last one stay.
  const [isLit, setLit] = useState(true);
  const route = place.routes.find((r) => r.id === asked) ?? inLine(pick)[0];
  const chosen = isLit ? (route?.id ?? null) : null;
  const choose = (id: string | null) => {
    if (id) setAsked(id);
    setLit(id !== null);
  };
  const [open, setOpen] = useState<string[]>([SECTION_OF[props.tab] ?? ""]);
  const part = (id: string) => ({
    id,
    isOpen: open.includes(id),
    onOpen: (isOpen: boolean) => setOpen((all) => (isOpen ? [...all, id] : all.filter((one) => one !== id))),
  });
  const toAvalanche = () => {
    setOpen((all) => [...all, "avalanche"]);
    const name = document.getElementById("section-avalanche-name");
    name?.scrollIntoView({ block: "start" });
    name?.focus({ preventScroll: true });
  };
  const about = isDrawn && map.state === "ready" ? map.land.about : null;
  const box = "h-65 lg:h-auto lg:min-h-0 lg:flex-1";
  return (
    <div className={BODY}>
      {/* The room at the end is for the label of the sample. */}
      <div data-spot-top className="lg:flex lg:h-full lg:min-h-0 lg:flex-col lg:pb-9">
        {land ? (
          <Suspense fallback={<div className={"sky " + box} />}>
            <SpotMountain
              label={"3D view of " + place.name}
              map={map}
              chosen={chosen}
              onChoose={choose}
              onDrawn={setDrawn}
              className={box}
            />
          </Suspense>
        ) : (
          <div className={"sky relative overflow-hidden " + box}>
            <img src={mountain} alt="" className="absolute inset-0 size-full object-cover object-[50%_35%]" />
            <p className="glass absolute bottom-3 left-3 flex items-center gap-2 rounded-full px-3.5 py-1.5 text-[15px] font-bold">
              <Mountain aria-hidden="true" className="size-4" />
              No 3D view yet. The picture shows no real mountain.
            </p>
          </div>
        )}
        {about && <GroundNote routes={about.routes ?? []} sources={groundSources(about) ?? []} />}
      </div>
      <Column of={props.column}>
        {props.top}
        {/* Before the numbers, so that a phone shows it without a scroll. */}
        <PlaceWarning spot={spot} onOpen={toAvalanche} />
        <dl data-numbers className={cn("grid grid-cols-2 gap-x-3.5 gap-y-4.5 pb-5.5", warningOf(spot) && "mt-5")}>
          <Big name={"drive from " + props.town} note={trip.note} value={trip.time} />
          <Big name="climb" value={climbText(place.routes)} />
          <Big name="new snow, three days" value={snowText(fresh)} />
          <Big name="strongest gust" value={gustText(gust)} />
        </dl>
        <Section
          {...part("avalanche")}
          name="Avalanche"
          answer={avalancheLine(spot)}
          always={spot && <AvalancheHead spot={spot} />}
        >
          {spot && <AvalancheTab spot={spot} day={day} />}
          {route && (
            <Facts>
              <Fact name="Steepest part">{route.steepest}</Fact>
              <Fact name="Faces">{route.aspects.join(", ")}</Fact>
              <Fact name="Terrain in the notes">{route.terrain_class?.text}</Fact>
            </Facts>
          )}
        </Section>
        {route && <Routes pick={pick} drawn={about?.routes ?? []} route={route} chosen={chosen} onChoose={choose} />}
        <Section
          {...part("forecast")}
          name="Forecast"
          answer={forecastLine(place)}
          always={<DayBars place={place} date={date} />}
        >
          <ForecastPart place={place} date={date} names={props.names} />
        </Section>
        <Section {...part("past")} name="Past three weeks" answer={pastLine(place)}>
          <PastPart place={place} />
        </Section>
        {route && (
          <>
            <Section {...part("there")} name="Getting there" answer={thereLine(route)}>
              <GettingThere route={route} />
            </Section>
            <Section {...part("notes")} name="All the notes" answer={notesLine(route)}>
              <AllNotes route={route} />
            </Section>
          </>
        )}
      </Column>
    </div>
  );
}

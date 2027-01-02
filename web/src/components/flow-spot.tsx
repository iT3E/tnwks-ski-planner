import { ChevronDown, Mountain } from "lucide-react";
import { Tabs } from "radix-ui";
import { lazy, type ReactNode, Suspense, useState } from "react";
import { AvalancheTab } from "@/components/backcountry-place";
import { RouteLines } from "@/components/route-lines";
import type { SpotMountainProps } from "@/components/spot-mountain";
import { Out, Soft } from "@/components/detail";
import { WeatherTab } from "@/components/flow-weather";
import { useMountain } from "@/components/use-mountain";
import { dayText, PlaceWarning, Title, Unbroken } from "@/components/flow-parts";
import { Badge } from "@/components/ui/badge";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { type Lists, sentence } from "@/lib/backcountry";
import {
  climbText,
  closureText,
  type FlowRoute,
  gustText,
  milesText,
  type Pick,
  snowOn,
  snowText,
  spread,
  type Tab,
  TABS,
  tripText,
} from "@/lib/flow";
import { feet } from "@/lib/words";
import { groundSources } from "@/scene/pack";

function Fact({ name, value, note }: { name: string; value: string; note?: string }) {
  return (
    <div className="flex flex-col-reverse justify-end">
      <dt className="text-[13px] leading-snug text-muted-foreground">
        {name}
        {note && ", " + note}
      </dt>
      <dd className="text-[1.3rem] leading-tight font-bold"><Unbroken text={value} /></dd>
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
function Row({ name, children }: { name: string; children: ReactNode }) {
  const isEmpty = children === null || children === undefined || children === "" || children === false;
  return (
    <div className="grid gap-0.5 border-t py-2.5 first:border-t-0">
      <dt className="text-[13px] text-muted-foreground">{name}</dt>
      <dd className="text-[15px] leading-snug">
        {isEmpty ? <span className="text-muted-foreground">Not known</span> : children}
      </dd>
    </div>
  );
}

function RouteNotes({ route }: { route: FlowRoute }) {
  const start = route.trailhead;
  const access = route.winter_access;
  const plowed = access.plowed === null ? null : access.plowed ? "Plowed." : "Not plowed.";
  const opened = route.sources.filter((s) => s.opened);
  const gaps = route.sources_not_opened;
  const measured = route.climb?.from === "measured" ? "measured on our line" : "from the sources";
  return (
    <dl className="pb-2">
      <Row name="Start">{start && start.name + (start.stand_in ? ". " + start.stand_in : "")}</Row>
      <Row name="Winter access">{access.text || plowed}</Row>
      {!!access.closures?.length && (
        <Row name="Closed roads">
          {access.closures.map((c) => (
            <div key={c.name + c.from}>
              {closureText(c)}. <Out url={c.url}>Source</Out>
            </div>
          ))}
        </Row>
      )}
      <Row name="Good for">{route.good_for}</Row>
      <Row name="Hazards">{route.hazards.length > 0 && <Bullets list={route.hazards} />}</Row>
      <Row name="Turn around">{route.turn_around}</Row>
      <Row name="Climb">{route.climb && feet(route.climb.ft) + ", " + measured}</Row>
      <Row name="Steepest part">{route.steepest}</Row>
      <Row name="Faces">{route.aspects.join(", ")}</Row>
      <Row name="Terrain in the notes">{route.terrain_class?.text}</Row>
      <Row name="Distance">{route.distance}</Row>
      <Row name="High point">{route.high_point}</Row>
      <Row name="Season">{route.season}</Row>
      {route.sources_disagree.length > 0 && (
        <Row name="The sources disagree">
          <Bullets list={route.sources_disagree} />
        </Row>
      )}
      <Row name="How sure the notes are">{route.source_confidence}</Row>
      <Row name="Sources">
        <div className="grid gap-0.5">
          {opened.map((s) => (
            <div key={s.url + s.title}>
              <Out url={s.url}>{s.title}</Out>
            </div>
          ))}
          {gaps > 0 && (
            <p className="text-[13px] text-muted-foreground">
              {gaps} more that we could not open
            </p>
          )}
        </div>
      </Row>
    </dl>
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

/** The first route that fits is open, so that the notes are in sight without a tap. */
function BetaTab({ pick }: { pick: Pick }) {
  const fits = new Set(pick.routes.map((r) => r.id));
  const routes = [...pick.place.routes].sort((a, b) => Number(fits.has(b.id)) - Number(fits.has(a.id)));
  return (
    <div className="grid gap-3">
      {routes.map((r, i) => (
        <Collapsible key={r.id} defaultOpen={i === 0} data-route={r.id} className="rounded-2xl border px-4">
          <h3>
            <CollapsibleTrigger className="group/route flex min-h-16 w-full items-center gap-3 rounded-xl py-3 text-left outline-none focus-visible:ring-3 focus-visible:ring-ring/50">
              <span className="flex-1">
                <span className="block text-[17px] leading-snug font-bold">{r.name}</span>
                <span className="mt-0.5 block text-[13px] leading-snug font-normal text-muted-foreground">
                  {routeLine(r, pick.minutes[r.id])}
                </span>
              </span>
              {fits.has(r.id) && <Badge className="shrink-0">Fits</Badge>}
              <ChevronDown
                aria-hidden="true"
                className="size-4 shrink-0 text-muted-foreground transition-transform group-data-[state=open]/route:rotate-180"
              />
            </CollapsibleTrigger>
          </h3>
          <CollapsibleContent>
            <RouteNotes route={r} />
          </CollapsibleContent>
        </Collapsible>
      ))}
      <Soft>
        “Fits” is about the kind of day and the drive. It says nothing about the snow, and it is no
        permission to go.
      </Soft>
    </div>
  );
}

const NotYet = () => (
  <div className="grid justify-items-center gap-2 rounded-2xl bg-muted px-6 py-10 text-center">
    <Mountain aria-hidden="true" className="size-8 text-muted-foreground" />
    <p className="text-lg font-bold">No 3D view yet</p>
    <p className="text-sm leading-snug text-muted-foreground">
      The mountain with the line of each route comes next. The picture on this page shows no real
      mountain.
    </p>
  </div>
);

// Only a person who opens the tab loads the view and its data.
const SpotMountain = lazy(() => import("@/components/spot-mountain").catch(() => ({ default: NotLoaded })));
const NotLoaded = (_props: SpotMountainProps) => <p>The map did not load. Try again later.</p>;

function ViewTab({ pick, land }: { pick: Pick; land: string }) {
  const { place } = pick;
  const map = useMountain(place.id, land);
  const [chosen, setChosen] = useState<string | null>((pick.routes[0] ?? place.routes[0])?.id ?? null);
  const [isDrawn, setDrawn] = useState(false);
  const box = "h-[min(60svh,26rem)] min-h-80 rounded-2xl";
  return (
    <Suspense fallback={<div className={"sky " + box} />}>
      <SpotMountain
        label={"3D view of " + place.name}
        map={map}
        chosen={chosen}
        onChoose={setChosen}
        onDrawn={setDrawn}
        className={box}
      />
      {isDrawn && map.state === "ready" && (
        <RouteLines
          routes={map.land.about.routes ?? []}
          sources={groundSources(map.land.about) ?? []}
          chosen={chosen}
          onChoose={setChosen}
        />
      )}
    </Suspense>
  );
}

export function SpotScreen(props: {
  pick: Pick;
  land: string | null;
  day: Lists;
  date: string;
  tab: Tab;
  names: Record<string, string>;
  onTab(tab: Tab): void;
}) {
  const { pick, day, date, tab } = props;
  const { place, spot, trip } = pick;
  const { fresh, gust } = snowOn(place, date);
  const [moved, setMoved] = useState(0);
  const toAvalanche = () => {
    props.onTab("avalanche");
    setMoved((n) => n + 1);
  };
  return (
    <>
      <Title over={dayText(date)}>{place.name}</Title>
      <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-3">
        <Fact name="drive" note={trip.note} value={trip.time} />
        <Fact name="climb" value={climbText(place.routes)} />
        <Fact name="new snow, three days" value={snowText(fresh)} />
        <Fact name="strongest gust" value={gustText(gust)} />
      </dl>
      {tab !== "avalanche" && <PlaceWarning spot={spot} onOpen={toAvalanche} />}
      <Tabs.Root key={place.id + moved} value={tab} onValueChange={(v) => props.onTab(v as Tab)} className="mt-5">
        <Tabs.List aria-label={"About " + place.name} className="flex gap-1 rounded-2xl bg-muted p-1">
          {TABS.map(([id, name]) => (
            <Tabs.Trigger
              key={id}
              value={id}
              autoFocus={moved > 0 && id === "avalanche" && tab === id}
              className="min-h-11 min-w-11 flex-auto rounded-xl px-1 text-[15px] font-semibold text-muted-foreground outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 data-[state=active]:bg-background data-[state=active]:text-foreground data-[state=active]:shadow-sm"
            >
              {name}
            </Tabs.Trigger>
          ))}
        </Tabs.List>
        <Tabs.Content value="beta" className="mt-4 outline-none">
          <BetaTab pick={pick} />
        </Tabs.Content>
        <Tabs.Content value="3d" className="mt-4 outline-none">
          {props.land ? <ViewTab pick={pick} land={props.land} /> : <NotYet />}
        </Tabs.Content>
        <Tabs.Content value="avalanche" className="mt-4 outline-none">
          {spot ? <AvalancheTab spot={spot} day={day} /> : <p>{sentence("No avalanche data for this place")}</p>}
        </Tabs.Content>
        <Tabs.Content value="weather" className="mt-4 outline-none">
          <WeatherTab place={place} date={date} names={props.names} />
        </Tabs.Content>
      </Tabs.Root>
    </>
  );
}

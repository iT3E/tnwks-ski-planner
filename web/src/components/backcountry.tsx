import { CloudOff } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Danger, Notice, NoRank, Rank, Source, Swatch } from "@/components/backcountry-place";
import { FlowMap } from "@/components/flow-map";
import { Ask, Back, DayCall, Days, More, Row, RowHead, Title } from "@/components/flow-parts";
import { SpotScreen } from "@/components/flow-spot";
import { Band, BODY, Column, SCREEN } from "@/components/sides";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useBackcountry } from "@/components/use-backcountry";
import { cautionCount, CLASSES, headline, type Lists, linksOf, listWarning, SAMPLE, sentence, type Spot, spotsOf, warningOf } from "@/lib/backcountry";
import {
  type Address,
  type Area,
  areaSnow,
  areasOf,
  climbText,
  HOME,
  KINDS,
  letter,
  type Pick,
  pointOf,
  snowText,
  spread,
  tripText,
  type Wish,
} from "@/lib/flow";
import { longDay } from "@/lib/words";

/** Fixed to the lower edge of the window, above everything. It is the one label of each screen. */
const SampleBar = () => (
  <p
    role="note"
    data-sample-bar
    className="fixed inset-x-0 bottom-0 z-50 bg-primary px-4 pt-2 pb-[max(0.5rem,env(safe-area-inset-bottom))] text-center text-sm leading-5 font-bold text-primary-foreground"
  >
    {SAMPLE}
  </p>
);

/** Explains once which parts are our work. */
function OursBox({ spots }: { spots: Spot[] }) {
  const names = [
    ...new Set(linksOf(spots.map((s) => ({ ...s, official_forecast: null }))).map((l) => l.name)),
  ];
  return (
    <section className="mt-6 rounded-2xl bg-muted px-4 py-3.5 text-[15px] leading-snug">
      <h2 className="text-base font-bold">Ours, and not from the center</h2>
      <p className="mt-1">
        The rank, the cautions and the terrain classes are our own. They are not a statement of{" "}
        {names.join(" or ") || "an avalanche center"}. The classes are output of a model, with no field
        check. Simple terrain can still avalanche.
      </p>
      <ul className="mt-2.5 flex flex-wrap gap-x-4 gap-y-1.5 font-semibold">
        {Object.entries(CLASSES).map(([name, word]) => (
          <li key={name} className="flex items-center gap-1.5">
            <Swatch name={name} />
            {word}
          </li>
        ))}
      </ul>
    </section>
  );
}

const Small = ({ children }: { children: ReactNode }) => (
  <p className="mt-3 text-[15px] leading-snug text-muted-foreground">{children}</p>
);

/** The places that need a look at the avalanche part, and why. A published rating has its credit here. */
function warningFor(picks: Pick[]): ReactNode {
  const warning = listWarning(picks.map((p) => ({ name: p.place.name, spot: p.spot })));
  if (!warning) return null;
  return (
    <div data-list-warning>
      <p className="text-[15px] leading-snug font-bold">{warning.text}</p>
      {warning.quoted.map((spot) => (
        <Source key={spot.place} spot={spot} />
      ))}
    </div>
  );
}

/** The shortest drive to any route, also to one that does not fit. */
const nearestOf = (a: Area) => spread(a.picks.flatMap((p) => Object.values(p.minutes)))?.low;

function HomeScreen(props: { areas: Area[]; day: Lists; wish: Wish; onArea(slug: string): void }) {
  const { areas, wish } = props;
  const [isAll, setAll] = useState(false);
  // The ones that fit are first, so the number of a row is the same in both parts.
  const fit = areas.filter((a) => a.count);
  const rest = areas.filter((a) => !a.count);
  const row = (a: Area) => {
    const warning = warningFor(a.picks);
    return (
      <li key={a.slug} data-area={a.slug} className="border-t">
        <Row
          pin={areas.indexOf(a) + 1}
          isFit={a.count > 0}
          name={a.name}
          text={a.countText}
          cells={[
            ["Drive", tripText(spread([a.nearest ?? nearestOf(a)]))],
            ["New snow", snowText(areaSnow(a, wish.date))],
          ]}
          onClick={() => props.onArea(a.slug)}
        />
        {warning && <div className="pb-3 pl-10">{warning}</div>}
      </li>
    );
  };
  return (
    <>
      <DayCall day={props.day} />
      <RowHead columns={["Drive", "New snow"]}>
        {fit.length ? fit.length + (fit.length === 1 ? " area fits" : " areas fit") : "Nothing fits"}
      </RowHead>
      {!fit.length && (
        <p className="pb-3 text-[17px] leading-snug">Try another day, a longer drive, or another kind of day.</p>
      )}
      <ul>{fit.map(row)}</ul>
      {rest.length > 0 && (
        <More
          count={rest.length}
          isOpen={isAll}
          warning={warningFor(rest.flatMap((a) => a.picks))}
          onOpen={setAll}
        />
      )}
      {isAll && <ul>{rest.map(row)}</ul>}
      <Small>{KINDS[wish.kind].text}</Small>
      <Small>
        Shortest drive first. The drive is to the nearest route that fits. New snow is the most at any spot
        there that we know, over three days.
      </Small>
    </>
  );
}

/** The avalanche part of one spot in the list. */
function SpotRisk({ spot }: { spot: Spot | null }) {
  const name = spot?.terrain?.class;
  if (!spot)
    return (
      <div className="flex items-start justify-between gap-4 pb-4 pl-10">
        <p className="font-bold">No avalanche data for this place</p>
        <NoRank />
      </div>
    );
  return (
    <div className="grid gap-3 pb-4 pl-10">
      <Notice spot={spot} />
      <div className="flex items-start justify-between gap-4">
        <Danger spot={spot} />
        <Rank spot={spot} />
      </div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl bg-muted px-3.5 py-2.5 text-[15px]">
        <span className="w-full text-sm text-muted-foreground">Ours, not from the center</span>
        {name && (
          <span className="flex items-center gap-2 font-bold">
            <Swatch name={name} />
            {CLASSES[name]} terrain
          </span>
        )}
        <span className="font-semibold">{cautionCount(spot)}</span>
      </div>
    </div>
  );
}

function AreaScreen(props: { area: Area; day: Lists; wish: Wish; onPlace(id: string): void }) {
  const { area, day, wish } = props;
  const fit = area.picks.filter((p) => p.routes.length);
  const rest = area.picks.filter((p) => !p.routes.length);
  const row = (p: Pick) => (
    <li key={p.place.id} data-place={p.place.id} className="border-t">
      <Row
        pin={area.picks.indexOf(p) + 1}
        isFit={p.routes.length > 0}
        name={p.place.name}
        text={[p.text, p.trip.note].filter(Boolean).join(", ")}
        cells={[
          ["Drive", p.trip.time],
          ["Climb", climbText(p.routes.length ? p.routes : p.place.routes)],
        ]}
        onClick={() => props.onPlace(p.place.id)}
      />
      <SpotRisk spot={p.spot} />
    </li>
  );
  return (
    <>
      <DayCall day={day} />
      <RowHead columns={["Drive", "Climb"]}>
        {fit.length ? fit.length + (fit.length === 1 ? " spot fits" : " spots fit") : "No spot fits"}
      </RowHead>
      <ul>{fit.map(row)}</ul>
      {/* No button here: each spot shows its whole avalanche part without a tap. */}
      {rest.length > 0 && (
        <>
          <h2 className="mt-6 pb-2 text-[21px] leading-tight font-bold tracking-tight">
            {rest.length === 1 ? "1 spot does not fit" : rest.length + " spots do not fit"}
          </h2>
          <More count={rest.length} isOpen={false} warning={warningFor(rest)} onOpen={() => {}} />
        </>
      )}
      <Small>{KINDS[wish.kind].text}</Small>
      <Small>
        Spots with a route for {KINDS[wish.kind].none} come first. In each part the ranked ones are on top, and
        High or Extreme stands after them. No rank does not mean better or worse. The letter in a circle is the
        pin on the map.
      </Small>
      <OursBox spots={spotsOf(day)} />
      <Small>{sentence(day.late)}</Small>
    </>
  );
}

/** The whole side. It only ever gets invented places and days. */
export default function Backcountry(props: { address: Address; onGo(next: Address | null): void }) {
  const { address, onGo } = props;
  const { answer, days, failed, wrongClock, retry } = useBackcountry();
  const [asked, setAsked] = useState<Partial<Wish>>({});
  const column = useRef<HTMLElement>(null);
  const day = days.find((d) => d.ski_day === asked.date) ?? days[0];
  const wish: Wish = {
    kind: asked.kind ?? "gentler",
    town: asked.town ?? answer?.starts[0]?.id ?? "",
    limit: asked.limit === undefined ? 180 : asked.limit,
    date: day?.ski_day ?? "",
  };
  const areas = answer && day ? areasOf(answer, wish, day) : [];
  const ofPlace = areas.find((a) => a.picks.some((p) => p.place.id === address.place));
  const pick = ofPlace?.picks.find((p) => p.place.id === address.place);
  // An address can hold a name that does not exist. Then the first screen shows.
  const area = pick ? undefined : areas.find((a) => a.slug === address.area);
  const screen = pick ? "place " + pick.place.id : area ? "area " + area.slug : "home";
  const isReady = !!day;
  useEffect(() => {
    scrollTo(0, 0);
    column.current?.scrollTo(0, 0);
    if (isReady && screen)
      document.querySelector<HTMLElement>("[data-headline]")?.focus({ preventScroll: true });
  }, [isReady, screen]);

  const onWish = (next: Partial<Wish>) => setAsked((old) => ({ ...old, ...next }));
  const toArea = (slug: string) => onGo({ ...HOME, area: slug });
  const toPlace = (id: string) => onGo({ ...HOME, place: id });
  const hills = areas.flatMap((a) => (a.point ? [{ slug: a.slug, point: a.point }] : []));
  // By name, so that the drawn ground stays when the order of the areas changes.
  const ground = hills.sort((a, b) => a.slug.localeCompare(b.slug, "en")).map((h) => h.point);
  const top = (
    <>
      {wrongClock && (
        <div role="alert" className="mb-4 rounded-xl border-2 border-foreground px-3.5 py-3 text-[17px] font-bold">
          No avalanche ratings: check the clock of this device
        </div>
      )}
      {day && (
        <p role="status" className="sr-only">
          {longDay(day.ski_day)}: {headline(day).head}
        </p>
      )}
    </>
  );
  return (
    <div className={SCREEN}>
      <Band side="backcountry" onSide={(side) => onGo(side === "resorts" ? null : HOME)}>
        {pick && ofPlace ? (
          <>
            <Back text={ofPlace.name} onClick={() => toArea(ofPlace.slug)} />
            <Title>{pick.place.name}</Title>
          </>
        ) : area ? (
          <>
            <Back text="All areas" onClick={() => onGo(HOME)} />
            <Title>{area.name}</Title>
          </>
        ) : (
          <>
            <Title isHidden>Backcountry</Title>
            {answer && day && <Ask wish={wish} towns={answer.starts} onWish={onWish} />}
          </>
        )}
        {day && <Days days={days.map((d) => d.ski_day)} day={day.ski_day} onDay={(date) => onWish({ date })} />}
      </Band>
      {pick && answer && day ? (
        <SpotScreen
          key={pick.place.id + address.tab}
          pick={pick}
          day={day}
          date={wish.date}
          tab={address.tab}
          town={answer.starts.find((t) => t.id === wish.town)?.name ?? ""}
          names={answer.forecast_names}
          land={answer.land ?? null}
          top={top}
          column={column}
        />
      ) : (
        <div className={BODY}>
          <div className="sky relative h-65 overflow-hidden lg:h-full">
            {area ? (
              <FlowMap
                key={area.slug}
                label={"Map of " + area.name}
                towns={[]}
                town={wish.town}
                hills={ground}
                onOpen={toPlace}
                pins={area.picks.flatMap((p, i) => {
                  const point = pointOf(p.place);
                  const warning = warningOf(p.spot);
                  const sign = letter(i);
                  const label = [sign + ", " + p.place.name, p.text, warning].filter(Boolean).join(". ");
                  return point
                    ? [{ id: p.place.id, point, name: p.place.name, sign, label, isFit: p.routes.length > 0, hasWarning: !!warning }]
                    : [];
                })}
              />
            ) : (
              answer && (
                <FlowMap
                  label="Map of the areas"
                  towns={answer.starts}
                  town={wish.town}
                  hills={ground}
                  onOpen={toArea}
                  pins={areas.flatMap((a, i) => {
                    const sign = String(i + 1);
                    return a.point
                      ? [{ id: a.slug, point: a.point, name: a.name, sign, label: sign + ", " + a.name + ". " + a.countText, isFit: a.count > 0 }]
                      : [];
                  })}
                />
              )
            )}
          </div>
          <Column of={column}>
            {top}
            {answer && day ? (
              area ? (
                <AreaScreen key={area.slug} area={area} day={day} wish={wish} onPlace={toPlace} />
              ) : (
                <HomeScreen areas={areas} day={day} wish={wish} onArea={toArea} />
              )
            ) : failed ? (
              <div className="grid justify-items-start gap-3 py-8">
                <CloudOff aria-hidden="true" />
                <h2 className="text-2xl font-extrabold">No answer</h2>
                <p>We could not load the backcountry places.</p>
                <Button onClick={retry} className="min-h-11">
                  Try again
                </Button>
              </div>
            ) : (
              <div role="status" aria-label="Loading" className="grid gap-3 py-4">
                <Skeleton className="h-9 w-3/4" />
                <Skeleton className="h-5 w-full" />
                <Skeleton className="h-28 w-full" />
              </div>
            )}
          </Column>
        </div>
      )}
      <SampleBar />
    </div>
  );
}

import { CloudOff } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import mountain from "@/assets/made-up-mountain.png";
import { Danger, Notice, Rank, Swatch } from "@/components/backcountry-place";
import { FlowMap } from "@/components/flow-map";
import { Back, DayCall, dayText, DriveChoice, Kinds, Onward, Title, Unbroken } from "@/components/flow-parts";
import { SpotScreen } from "@/components/flow-spot";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { useBackcountry } from "@/components/use-backcountry";
import { cautionCount, CLASSES, headline, type Lists, linksOf, SAMPLE, sentence, type Spot, spotsOf, warningOf } from "@/lib/backcountry";
import {
  type Address,
  type Answer,
  type Area,
  areasOf,
  climbText,
  HOME,
  KINDS,
  type Pick,
  pointOf,
  snowOn,
  snowText,
  type Wish,
} from "@/lib/flow";
import { dayNumber, longDay, weekday } from "@/lib/words";

/** Fixed to the lower edge of the window, above everything. */
const SampleBar = () => (
  <p
    role="note"
    data-sample-bar
    className="fixed inset-x-0 bottom-0 z-50 bg-primary px-4 pt-2 pb-[max(0.5rem,env(safe-area-inset-bottom))] text-center text-sm leading-5 font-bold text-primary-foreground"
  >
    {SAMPLE}
  </p>
);

function Days(props: { days: string[]; day: string; onDay(day: string): void }) {
  return (
    <ToggleGroup
      type="single"
      value={props.day}
      onValueChange={(v) => v && props.onDay(v)}
      aria-label="Ski day"
      className="glass absolute inset-x-3 top-[max(0.75rem,env(safe-area-inset-top))] z-10 w-auto rounded-[1.25rem] p-1 lg:top-5 lg:right-auto lg:left-5 lg:w-[27rem]"
    >
      {props.days.map((d) => (
        <ToggleGroupItem
          key={d}
          value={d}
          aria-label={longDay(d)}
          className="grid h-14 min-w-0 flex-1 content-center justify-items-center gap-0.5 rounded-2xl! px-0 text-xs font-medium text-foreground hover:bg-white/80 hover:text-foreground data-[state=on]:bg-primary data-[state=on]:text-primary-foreground"
        >
          <span>{weekday(d)}</span>
          <span className="text-[17px] leading-5 font-bold">{dayNumber(d)}</span>
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  );
}

/** Explains once which parts are our work. */
function OursBox({ spots }: { spots: Spot[] }) {
  const names = [
    ...new Set(linksOf(spots.map((s) => ({ ...s, official_forecast: null }))).map((l) => l.name)),
  ];
  return (
    <section className="mt-6 rounded-2xl bg-muted px-4 py-3.5 text-[13px] leading-snug">
      <h2 className="text-sm font-bold">Ours, and not from the center</h2>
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

/** The places of an area that need a look at the avalanche part, by name. */
function areaWarning(area: Area): string | null {
  const names = area.picks.filter((p) => warningOf(p.spot)).map((p) => p.place.name);
  if (!names.length) return null;
  return "Look at the avalanche part first: " + names.join(", ");
}

function HomeScreen(props: {
  answer: Answer;
  areas: Area[];
  day: Lists;
  wish: Wish;
  onWish(next: Partial<Wish>): void;
  onArea(slug: string): void;
}) {
  const { areas, wish, answer } = props;
  const town = answer.starts.find((t) => t.id === wish.town)?.name;
  const fit = areas.filter((a) => a.count);
  const rest = areas.filter((a) => !a.count);
  return (
    <>
      <Title over={dayText(wish.date)}>What kind of day?</Title>
      <Kinds kind={wish.kind} onKind={(kind) => props.onWish({ kind })} />
      <DriveChoice wish={wish} towns={answer.starts} onWish={props.onWish} />
      <DayCall day={props.day} />
      <h2 className="mt-7 text-xl font-extrabold tracking-tight">{fit.length ? "Areas that fit" : "No route fits"}</h2>
      {!fit.length && (
        <p className="mt-1 text-[15px] leading-snug text-muted-foreground">
          Try another day, a longer drive, or another kind of day.
        </p>
      )}
      <ul className="divide-y">
        {fit.map((a) => {
          const warning = areaWarning(a);
          return (
            <li key={a.slug} data-area={a.slug} className="py-3">
              <Onward name={a.name} text={a.countText} onClick={() => props.onArea(a.slug)} />
              <p className="text-sm leading-snug text-muted-foreground">
                {a.trips === "Drive not known" ? a.trips : a.trips + " from " + town}
              </p>
              <p className="mt-0.5 text-sm leading-snug">
                {a.picks
                  .filter((p) => p.routes.length)
                  .map((p) => p.place.name)
                  .join(", ")}
              </p>
              {warning && <p className="mt-1.5 text-sm leading-snug font-bold">{warning}</p>}
            </li>
          );
        })}
      </ul>
      {rest.length > 0 && (
        <section className="mt-4">
          <h2 className="text-[15px] font-bold">{fit.length ? "Nothing that fits" : "All areas"}</h2>
          <div className="mt-2 flex flex-wrap gap-2">
            {rest.map((a) => (
              <Button key={a.slug} variant="outline" className="min-h-11 rounded-full" onClick={() => props.onArea(a.slug)}>
                {a.name}
              </Button>
            ))}
          </div>
        </section>
      )}
    </>
  );
}

const Small = ({ name, value, note }: { name: string; value: string; note?: string }) => (
  <div className="flex flex-col-reverse justify-end">
    <dt className="text-[13px] leading-snug text-muted-foreground">
      {name}
      {note && <span className="block">{note}</span>}
    </dt>
    <dd className="text-[15px] leading-snug font-bold"><Unbroken text={value} /></dd>
  </div>
);

const letter = (n: number) => String.fromCharCode(65 + n);

function SpotCard({ pick, sign, date, onOpen }: { pick: Pick; sign: string; date: string; onOpen(): void }) {
  const { place, spot, trip } = pick;
  const name = spot?.terrain?.class;
  return (
    <li data-place={place.id} className="grid gap-3 border-t py-4">
      <Onward
        sign={
          <span aria-hidden="true" className="grid size-9 shrink-0 place-items-center rounded-full bg-muted text-[15px] font-bold">
            {sign}
          </span>
        }
        name={place.name}
        text={pick.text}
        onClick={onOpen}
      />
      <dl className="grid grid-cols-3 gap-3">
        <Small name="drive" note={trip.note} value={trip.time} />
        <Small name="climb" value={climbText(place.routes)} />
        <Small name="new snow, three days" value={snowText(snowOn(place, date).fresh)} />
      </dl>
      {spot ? (
        <>
          <Notice spot={spot} />
          <div className="flex items-start justify-between gap-4">
            <Danger spot={spot} />
            <Rank spot={spot} />
          </div>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl bg-muted px-3.5 py-2.5 text-sm">
            <span className="w-full text-[13px] text-muted-foreground">Ours, not from the center</span>
            {name && (
              <span className="flex items-center gap-2 font-bold">
                <Swatch name={name} />
                {CLASSES[name]} terrain
              </span>
            )}
            <span className="font-semibold">{cautionCount(spot)}</span>
          </div>
        </>
      ) : (
        <p className="font-bold">No avalanche data for this place</p>
      )}
    </li>
  );
}

function AreaScreen(props: { area: Area; day: Lists; wish: Wish; onWish(next: Partial<Wish>): void; onPlace(id: string): void }) {
  const { area, day, wish } = props;
  const fits = area.picks.filter((p) => p.routes.length).length;
  return (
    <>
      <Title over={dayText(wish.date)}>{area.name}</Title>
      <Kinds kind={wish.kind} onKind={(kind) => props.onWish({ kind })} />
      <DayCall day={day} />
      <h2 className="mt-7 mb-3 text-xl font-extrabold tracking-tight">
        {fits} of {area.picks.length} {area.picks.length === 1 ? "spot fits" : "spots fit"}
      </h2>
      <ul>
        {area.picks.map((p, i) => (
          <SpotCard key={p.place.id} pick={p} sign={letter(i)} date={wish.date} onOpen={() => props.onPlace(p.place.id)} />
        ))}
      </ul>
      <p className="text-[13px] leading-snug text-muted-foreground">
        Spots with a route for {KINDS[wish.kind].none} come first. In each part the ranked ones are
        on top, and High or Extreme stands after them. No rank does not mean better or worse.
      </p>
      <OursBox spots={spotsOf(day)} />
      <p className="mt-4 text-[13px] leading-snug text-muted-foreground">{sentence(day.late)}</p>
    </>
  );
}

/** The whole screen. It only ever gets invented places and days. */
export default function Backcountry(props: { address: Address; onGo(next: Address | null, isSame?: boolean): void }) {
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
  return (
    <div className="lg:grid lg:h-dvh lg:grid-cols-[minmax(0,1fr)_27.5rem]">
      <div className="sky relative h-[23rem] overflow-hidden lg:h-dvh">
        {pick ? (
          <img
            src={mountain}
            alt=""
            className="absolute inset-0 size-full object-cover object-[50%_35%] lg:object-bottom"
          />
        ) : area ? (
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
              const label = [letter(i) + ", " + p.place.name, p.text, warning].filter(Boolean).join(". ");
              return point
                ? [{ id: p.place.id, point, name: p.place.name, sign: letter(i), label, isFit: p.routes.length > 0, hasWarning: !!warning }]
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
              pins={areas.flatMap((a) =>
                a.point
                  ? [{ id: a.slug, point: a.point, name: a.name, sign: String(a.count), label: a.name + ". " + a.countText, isFit: a.count > 0 }]
                  : [],
              )}
            />
          )
        )}
        {day && <Days days={days.map((d) => d.ski_day)} day={day.ski_day} onDay={(date) => onWish({ date })} />}
        <p className="glass absolute bottom-9 left-3 rounded-full px-3.5 py-1.5 text-[13px] font-bold lg:bottom-14 lg:left-5">
          {SAMPLE}
        </p>
      </div>
      <main
        ref={column}
        data-column
        className="relative z-10 -mt-6 rounded-t-[1.75rem] bg-background px-5 pt-3 pb-20 lg:mt-0 lg:h-dvh lg:overflow-y-auto lg:rounded-none lg:border-l lg:px-7 lg:pt-5"
      >
        <div className="mb-1 flex items-center justify-between gap-3">
          {pick && ofPlace ? (
            <Back text={"Back to " + ofPlace.name} onClick={() => toArea(ofPlace.slug)} />
          ) : area ? (
            <Back text="Back to all areas" onClick={() => onGo(HOME)} />
          ) : (
            <Back text="Back to the resorts" onClick={() => onGo(null)} />
          )}
          <Badge variant="outline" className="shrink-0 text-muted-foreground">
            Sample data
          </Badge>
        </div>
        {wrongClock && (
          <div role="alert" className="mb-4 rounded-xl border-2 border-foreground px-3.5 py-3 text-[15px] font-bold">
            No avalanche ratings: check the clock of this device
          </div>
        )}
        {answer && day ? (
          <>
            <p role="status" className="sr-only">
              {longDay(day.ski_day)}: {headline(day).head}
            </p>
            {pick ? (
              <SpotScreen
                key={pick.place.id}
                pick={pick}
                day={day}
                date={wish.date}
                tab={address.tab}
                names={answer.forecast_names}
                land={answer.land ?? null}
                onTab={(tab) => onGo({ ...HOME, place: pick.place.id, tab }, true)}
              />
            ) : area ? (
              <AreaScreen area={area} day={day} wish={wish} onWish={onWish} onPlace={toPlace} />
            ) : (
              <HomeScreen answer={answer} areas={areas} day={day} wish={wish} onWish={onWish} onArea={toArea} />
            )}
          </>
        ) : failed ? (
          <div className="grid justify-items-start gap-3 py-8">
            <CloudOff aria-hidden="true" />
            <h1 className="text-2xl font-extrabold">No answer</h1>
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
      </main>
      <SampleBar />
    </div>
  );
}

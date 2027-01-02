import { ArrowLeft, ChevronDown, ChevronRight, TriangleAlert } from "lucide-react";
import { type ReactNode, useId } from "react";
import { Dot, Source } from "@/components/backcountry-place";
import { Out } from "@/components/detail";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import {
  headline,
  isHigh,
  type Lists,
  linksOf,
  NO_CALL,
  type Spot,
  spotsOf,
  warningOf,
} from "@/lib/backcountry";
import { type Kind, KINDS, LIMITS, type Town, type Wish } from "@/lib/flow";
import { longDay } from "@/lib/words";

/** A number stays on one line with its unit. A range may break before its second number. */
export function Unbroken({ text }: { text: string }) {
  const [low = "", high] = text.split(" to ");
  return (
    <>
      <span className="whitespace-nowrap">{low}</span>
      {high && (
        <>
          {" to "}
          <span className="whitespace-nowrap">{high}</span>
        </>
      )}
    </>
  );
}

/** The title of each screen. It takes the focus when the screen changes. */
export function Title({ over, children }: { over: string; children: ReactNode }) {
  return (
    <>
      <p className="text-[15px] text-muted-foreground">{over}</p>
      <h1
        tabIndex={-1}
        data-headline
        className="mt-0.5 text-[2rem] leading-[1.08] font-extrabold tracking-[-0.03em] outline-none"
      >
        {children}
      </h1>
    </>
  );
}

export function Back({ text, onClick }: { text: string; onClick(): void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="-ml-2 flex min-h-11 items-center gap-1.5 rounded-xl px-2 text-left text-sm font-semibold text-blue outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50"
    >
      <ArrowLeft aria-hidden="true" className="size-4 shrink-0" />
      {text}
    </button>
  );
}

/** A row that leads on. */
export function Onward({ sign, name, text, onClick }: { sign?: ReactNode; name: string; text: string; onClick(): void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="group -mx-2 flex min-h-12 w-[calc(100%+1rem)] items-center gap-3 rounded-xl px-2 py-1 text-left outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
    >
      {sign}
      <span className="flex-1">
        <span className="block text-xl leading-tight font-extrabold tracking-tight group-hover:underline">{name}</span>
        <span className="mt-0.5 block text-[15px] leading-snug font-semibold text-blue">{text}</span>
      </span>
      <ChevronRight aria-hidden="true" className="size-5 shrink-0 text-muted-foreground" />
    </button>
  );
}

export function Kinds({ kind, onKind }: { kind: Kind; onKind(kind: Kind): void }) {
  return (
    <>
      <ToggleGroup
        type="single"
        value={kind}
        onValueChange={(v) => v && onKind(v as Kind)}
        aria-label="Kind of day"
        spacing={2}
        className="mt-3 flex w-full flex-wrap"
      >
        {Object.entries(KINDS).map(([id, { name }]) => (
          <ToggleGroupItem
            key={id}
            value={id}
            className="h-11 rounded-full! bg-muted px-4 text-[15px] font-semibold text-foreground hover:bg-accent hover:text-foreground data-[state=on]:bg-primary data-[state=on]:text-primary-foreground"
          >
            {name}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
      <p className="mt-2.5 text-sm leading-snug text-muted-foreground">{KINDS[kind].text}</p>
    </>
  );
}

function Choice(props: {
  label: string;
  value: string;
  options: [string, string][];
  onValue(value: string): void;
}) {
  const id = useId();
  return (
    <div className="min-w-0 flex-1">
      <label htmlFor={id} className="text-[13px] text-muted-foreground">
        {props.label}
      </label>
      <div className="relative mt-1">
        <select
          id={id}
          value={props.value}
          onChange={(e) => props.onValue(e.target.value)}
          className="h-12 w-full cursor-pointer appearance-none truncate rounded-xl border border-input bg-background pr-9 pl-3.5 text-base font-semibold outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/40"
        >
          {props.options.map(([value, text]) => (
            <option key={value} value={value}>
              {text}
            </option>
          ))}
        </select>
        <ChevronDown
          aria-hidden="true"
          className="pointer-events-none absolute top-4 right-3 size-4 text-muted-foreground"
        />
      </div>
    </div>
  );
}

/** Where the drive starts, and how long it may take. The day is on the map. */
export function DriveChoice({ wish, towns, onWish }: { wish: Wish; towns: Town[]; onWish(next: Partial<Wish>): void }) {
  return (
    <div className="mt-4 flex gap-3">
      <Choice
        label="Driving from"
        value={wish.town}
        options={towns.map((t) => [t.id, t.name])}
        onValue={(town) => onWish({ town })}
      />
      <Choice
        label="Longest drive"
        value={String(wish.limit)}
        options={LIMITS.map(([text, limit]) => [String(limit), text])}
        onValue={(v) => onWish({ limit: LIMITS.find(([, limit]) => String(limit) === v)?.[1] ?? null })}
      />
    </div>
  );
}

/** The call of the day, on the first two screens. With no call it has a frame. */
export function DayCall({ day }: { day: Lists }) {
  const { head, stop, text, top } = headline(day);
  const links = linksOf(spotsOf(day).filter((s) => s.high));
  const credit = top ? (
    <Source spot={top} />
  ) : (
    links.map((l) => (
      <div key={l.url} className="text-sm">
        <Out url={l.url}>{l.name}</Out>
      </div>
    ))
  );
  const isStop = head === NO_CALL;
  return (
    <section
      data-call
      aria-label="Avalanche danger of the day"
      className={
        "mt-5 flex gap-3 rounded-2xl px-4 py-3.5 " + (isStop ? "border-2 border-foreground" : "bg-muted")
      }
    >
      {isStop ? (
        <TriangleAlert aria-hidden="true" className="mt-0.5 size-5 shrink-0" />
      ) : (
        top?.published && <Dot danger={top.published.danger} className="mt-0.5" />
      )}
      <div className="text-[15px] leading-snug">
        <h2 className="text-lg leading-tight font-extrabold">{head}</h2>
        {stop && <p className="mt-1 font-bold">{stop}</p>}
        <p className="mt-1">{text}</p>
        {credit}
      </div>
    </section>
  );
}

/** What nobody may miss about one place, before anything else of it. */
export function PlaceWarning({ spot, onOpen }: { spot: Spot | null; onOpen(): void }) {
  const text = warningOf(spot);
  if (!text) return null;
  return (
    <div data-warning className="mt-4 rounded-2xl border-2 border-foreground px-4 pt-3 pb-1.5">
      <p className="flex items-center gap-2 text-[17px] leading-tight font-bold">
        {spot?.published && isHigh(spot) ? (
          <Dot danger={spot.published.danger} />
        ) : (
          <TriangleAlert aria-hidden="true" className="size-5 shrink-0" />
        )}
        <span>{text}</span>
      </p>
      {spot?.published && isHigh(spot) && (
        <>
          <p className="mt-1 text-[13px] text-muted-foreground">published danger</p>
          <Source spot={spot} />
        </>
      )}
      <button
        type="button"
        onClick={onOpen}
        className="-ml-2 flex min-h-11 items-center rounded-lg px-2 text-sm font-semibold text-blue outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        Read the avalanche part
      </button>
    </div>
  );
}

export const dayText = (date: string) => "Backcountry, " + longDay(date);

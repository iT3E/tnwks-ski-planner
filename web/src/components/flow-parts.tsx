import { ArrowLeft, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";
import { Dot, Source } from "@/components/backcountry-place";
import { Out } from "@/components/detail";
import { DAY, DAYS, Inline } from "@/components/sides";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import {
  callLinks,
  headline,
  isHigh,
  type Lists,
  NO_CALL,
  SAMPLE,
  type Spot,
  warningOf,
} from "@/lib/backcountry";
import { type Kind, KINDS, LIMITS, type Town, type Wish } from "@/lib/flow";
import { cn } from "@/lib/utils";
import { dayNumber, longDay, spokenTimes, weekday } from "@/lib/words";

/** A number stays on one line with its unit. A range takes two lines at most: "2 h 20 to" and "2 h 35". */
export function Unbroken({ text }: { text: string }) {
  const [low = "", high] = text.split(" to ");
  const spoken = spokenTimes(text);
  return (
    <>
      <span data-unbroken aria-hidden={spoken === text ? undefined : "true"}>
        <span className="whitespace-nowrap">{high ? low + " to" : low}</span>
        {high && (
          <>
            {" "}
            <span className="whitespace-nowrap">{high}</span>
          </>
        )}
      </span>
      {spoken !== text && <span className="sr-only">{spoken}</span>}
    </>
  );
}

/** Fixed to the lower edge of the window, above everything. It is the one label of each screen. */
export const SampleBar = () => (
  <p
    role="note"
    data-sample-bar
    className="fixed inset-x-0 bottom-0 z-50 bg-primary px-4 pt-2 pb-[max(0.5rem,env(safe-area-inset-bottom))] text-center text-sm leading-5 font-bold text-primary-foreground"
  >
    {SAMPLE}
  </p>
);

/** The title of each screen, in the band. It takes the focus when the screen changes. */
export function Title({ children, isHidden }: { children: ReactNode; isHidden?: boolean }) {
  return (
    <h1
      tabIndex={-1}
      data-headline
      className={
        isHidden ? "sr-only" : "text-[2rem] leading-[1.08] font-extrabold tracking-[-0.03em] text-balance outline-none"
      }
    >
      {children}
    </h1>
  );
}

/** It shows the name alone, and says where it leads. */
export function Back({ text, onClick }: { text: string; onClick(): void }) {
  return (
    <button
      type="button"
      aria-label={"Back to " + text}
      onClick={onClick}
      className="mt-2 -ml-2 flex min-h-11 items-center gap-1.5 rounded-xl px-2 text-left text-base font-semibold text-white outline-none hover:bg-white/10 focus-visible:ring-3 focus-visible:ring-focus"
    >
      <ArrowLeft aria-hidden="true" className="size-4.5 shrink-0" />
      {text}
    </button>
  );
}

/** The filters as one sentence. */
export function Ask({ wish, towns, onWish }: { wish: Wish; towns: Town[]; onWish(next: Partial<Wish>): void }) {
  return (
    <p data-ask className="mt-3.5 text-[25px] leading-[1.42] font-medium text-balance text-[#e6eef5]">
      Show me{" "}
      <Inline
        label="Kind of day"
        value={wish.kind}
        options={Object.entries(KINDS).map(([id, kind]) => [id, kind.say])}
        onValue={(kind) => onWish({ kind: kind as Kind })}
      />{" "}
      within{" "}
      <Inline
        label="Longest drive"
        value={String(wish.limit)}
        options={LIMITS.map(([text, limit]) => [String(limit), text])}
        onValue={(v) => onWish({ limit: LIMITS.find(([, limit]) => String(limit) === v)?.[1] ?? null })}
      />{" "}
      of{" "}
      <Inline
        label="Driving from"
        value={wish.town}
        options={towns.map((t) => [t.id, t.name])}
        onValue={(town) => onWish({ town })}
      />
    </p>
  );
}

export function Days(props: { days: string[]; day: string; onDay(day: string): void }) {
  // Seven days have no room for the name and the number in one line on a phone.
  const isMany = props.days.length > 50;
  return (
    <ToggleGroup
      type="single"
      value={props.day}
      onValueChange={(v) => v && props.onDay(v)}
      aria-label="Ski day"
      className={DAYS}
    >
      {props.days.map((d) => (
        <ToggleGroupItem key={d} value={d} aria-label={longDay(d)} className={cn(DAY, isMany && "flex-col gap-0")}>
          {isMany ? (
            <>
              <span>{weekday(d)}</span>
              <span>{dayNumber(d)}</span>
            </>
          ) : (
            weekday(d) + " " + dayNumber(d)
          )}
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  );
}

const ROW = "grid w-full grid-cols-[minmax(0,1fr)_5.25rem_4.5rem] items-center gap-2";

/** The names of the columns. Each row says them again for a screen reader. */
export function RowHead({ children, columns }: { children: ReactNode; columns: [string, string] }) {
  return (
    <div className={cn(ROW, "mt-6 pb-2")}>
      <h2 className="text-[21px] leading-tight font-bold tracking-tight">{children}</h2>
      {columns.map((name) => (
        <span key={name} aria-hidden="true" className="text-right text-[15px] text-muted-foreground">
          {name}
        </span>
      ))}
    </div>
  );
}

/** A row that leads on. Its sign is the sign of the pin on the map. */
export function Row(props: {
  /** A number for an area. A letter for a spot, because a number beside a rank reads as one. */
  pin: number | string;
  isFit: boolean;
  name: string;
  text: string;
  cells: [label: string, value: string][];
  onClick(): void;
}) {
  return (
    <button
      type="button"
      onClick={props.onClick}
      className={cn(ROW, "min-h-17 rounded-lg py-2.5 text-left outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring")}
    >
      <span className="flex min-w-0 items-center gap-2.5">
        <span
          data-row-pin
          aria-hidden="true"
          className={cn(
            "grid size-7.5 shrink-0 place-items-center rounded-full text-[15px] font-bold text-white",
            props.isFit ? "bg-blue" : "bg-muted-foreground",
          )}
        >
          {props.pin}
        </span>
        <span className="min-w-0">
          <span className="block text-lg leading-tight font-bold">{props.name}</span>
          <span className="mt-0.5 block text-[15px] leading-snug text-muted-foreground">{props.text}</span>
        </span>
      </span>
      {props.cells.map(([label, value]) => (
        <span
          key={label}
          className={cn(
            "text-right leading-tight",
            value === "not known" ? "text-[15px] text-muted-foreground" : "text-[17px] font-bold",
          )}
        >
          <span className="sr-only">, {label}: </span>
          <Unbroken text={value} />
        </span>
      ))}
    </button>
  );
}

/** What does not fit stays one tap away. A warning in it is never hidden. */
export function More(props: { count: number; isOpen: boolean; warning: ReactNode; onOpen(isOpen: boolean): void }) {
  return (
    <>
      <button
        type="button"
        aria-expanded={props.isOpen}
        onClick={() => props.onOpen(!props.isOpen)}
        className="mt-1 flex min-h-12 w-full items-center rounded-lg border-t text-left text-base font-semibold text-blue outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring"
      >
        {props.isOpen ? "Hide" : "Show"} {props.count} more that {props.count === 1 ? "doesn’t" : "don’t"} fit
      </button>
      {!props.isOpen && props.warning && (
        <div data-hidden-warning className="pb-2">
          {props.warning}
        </div>
      )}
    </>
  );
}

/** The call of the day, on the first two screens. With no call it has a frame. */
export function DayCall({ day }: { day: Lists }) {
  const { head, stop, text, top } = headline(day);
  const links = callLinks(day, top);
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
        {top && <Source spot={top} />}
        {links.map((l) => (
          <div key={l.url} className="text-sm">
            <Out url={l.url}>{l.name}</Out>
          </div>
        ))}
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

import { ArrowLeft, ChevronDown, ChevronUp, Info } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { MountainView } from "@/components/mountain-view";
import { TownSelect } from "@/components/starts";
import { useMountain } from "@/components/use-mountain";
import { useWeek } from "@/components/use-week";
import { Warnings } from "@/components/warnings";
import type { Planner } from "@/lib/planner";
import { LIMIT } from "@/lib/starts";
import { cn } from "@/lib/utils";
import {
  driveOf,
  driveText,
  gapsOf,
  type Line,
  linesOf,
  type Shown,
  shownOn,
  spoken,
  tall,
  tooOld,
  whole,
} from "@/lib/week";
import { hasTop, known, longDay, ratingsMissing, weekday } from "@/lib/words";
import type { Choice } from "@/scene/scene";

const FOCUS = "outline-none focus-visible:ring-3 focus-visible:ring-white";
// Room over the mountain for the name and the number. The land ends soon under its foot, so
// that stands at the edge.
const FRONT = { top: 190, bottom: 6 };

/** The one screen of the resorts: the mountain, and the numbers as shapes. DESIGN.md has its rules. */
export function OneScreen(props: {
  plan: Planner;
  names: Record<string, string>;
  /** With the names of the backcountry places, for a warning. */
  spots: Record<string, string>;
  links: { name: string; url: string }[];
  /** The place that a person chose, or null for the pick. */
  chosen: string | null;
  onChoose(id: string | null): void;
  /** The mountain for a day with no pick. */
  fallback: string | null;
  onDetails(): void;
  /** Null when this server has no backcountry side. */
  onBackcountry: (() => void) | null;
}) {
  const { plan, names, chosen } = props;
  const { data, day, now } = plan;
  const [calls, again] = useWeek(plan);
  const [isOpen, setOpen] = useState(false);
  const [choice, setChoice] = useState<Choice | null>(null);
  const top = useRef<HTMLButtonElement>(null);
  const list = useId();

  const hasStart = plan.starts.length > 0;
  const isTooOld = data !== null && tooOld(data, now, calls);
  const at = { isTooOld, now, reportHours: data?.report_old_after_hours ?? 0 };
  const week = (data?.days ?? []).map((d) => shownOn(d, calls[d.date], chosen, at));
  const shown = week.find((d) => d.date === day) ?? null;
  const rows = data?.days.find((d) => d.date === day)?.resorts ?? [];
  const call = day ? calls[day] : undefined;
  const id = shown?.id ?? null;
  const name = id ? (names[id] ?? null) : null;
  const minutes = driveOf(call, id);
  const gaps =
    data && shown && hasStart
      ? gapsOf({ data, now, since: plan.since, shown, row: rows.find((r) => r.id === id), rows, call, isTooOld })
      : null;
  const hasDrive = Object.values(call?.drives[0]?.minutes ?? {}).some(known);

  // While the answer is on its way there is no mountain of another place.
  const waits = !data || (hasStart && shown?.state === "waits");
  // A day at home has a mountain and no name. With no answer there is no mountain.
  const other = !hasStart || shown?.state === "home" ? props.fallback : null;
  const [mapTry, setMapTry] = useState(0);
  const map = useMountain(waits ? null : (id ?? other), undefined, mapTry);
  const noMap = map.state === "failed";
  const marks = [gaps, noMap && "The map did not load."].filter(Boolean).join(" ");
  const about = map.state === "ready" ? map.land.about : null;
  useEffect(() => setChoice(null), [map.id]);
  useEffect(() => {
    if (!isOpen) return;
    const close = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      // What had the focus in the list is gone.
      top.current?.focus({ preventScroll: true });
    };
    addEventListener("keydown", close);
    return () => removeEventListener("keydown", close);
  }, [isOpen]);

  const choose = (next: string) => {
    setOpen(false);
    props.onChoose(next);
    top.current?.focus({ preventScroll: true });
  };
  const isAsking = plan.failed || call === null || call?.reason === "drives_not_known";
  const retry = () => {
    if (noMap) setMapTry((n) => n + 1);
    // A fault of the map alone is no reason to read the forecasts again.
    if (noMap && !isAsking) return;
    plan.retry();
    again();
  };
  const rated = data?.days.filter((d) => isTooOld || d.date === day) ?? [];
  const missing = ratingsMissing(data, rated.map((d) => d.date));
  const isHigh =
    rated.some((d) => hasTop(d.summary)) || (day !== null && plan.hiddenHigh.includes(day));
  const isWarned = isHigh || missing || plan.wrongClock;
  // The days stand under the warnings. So a tap on a day with a High goes up to it, or the
  // High would be out of sight.
  const warnings = useRef<HTMLDivElement>(null);
  const [taps, setTaps] = useState(0);
  useEffect(() => {
    if (taps && isHigh) warnings.current?.scrollIntoView({ block: "start", behavior: "instant" });
  }, [taps]);
  const chooseDay = (date: string) => {
    plan.setDay(date);
    setTaps((n) => n + 1);
  };

  return (
    <main
      data-one-screen
      className={cn("flex flex-col bg-blue-sky font-screen text-white", isWarned ? "min-h-full" : "h-full min-h-[30rem] overflow-hidden")}
    >
      {/* Empty while the avalanche part is off. A possible High is never behind a tap, and never
          in a box that cuts it: the page scrolls, and the whole screen is under the warnings. */}
      <div ref={warnings} className={cn("shrink-0", isWarned && "bg-background p-4 font-sans text-foreground")}>
        <Warnings
          highFirst
          days={rated}
          names={props.spots}
          now={now}
          missing={missing}
          wrongClock={plan.wrongClock}
          hiddenHigh={plan.hiddenHigh}
          links={props.links}
          data={data}
        />
      </div>
      <div className={cn("flex flex-col", isWarned ? "h-dvh min-h-[30rem] shrink-0" : "min-h-0 flex-1")}>
        <section aria-label="Where to ski" className="relative flex min-h-0 flex-1 flex-col">
          {/* Under the open list nothing of it can take the focus. */}
          <div inert={isOpen} className="contents">
          <MountainView
            bare={FRONT}
            name={names[id ?? other ?? ""] ?? null}
            named
            map={map}
            idle={false}
            choice={choice}
            onChoose={setChoice}
          />
          </div>
          {isOpen && <div aria-hidden="true" className="absolute inset-0 z-10 bg-navy/95" />}
          <div className="pointer-events-none relative z-20 mx-auto flex w-full max-w-6xl items-start px-5 pt-[max(1.25rem,env(safe-area-inset-top))] lg:px-10 lg:pt-8">
            {chosen && (
              <button
                type="button"
                aria-label="Back to the pick"
                onClick={() => {
                  setOpen(false);
                  props.onChoose(null);
                  top.current?.focus({ preventScroll: true });
                }}
                className={cn("pointer-events-auto -mt-1 -ml-3 grid size-11 shrink-0 place-items-center rounded-full", FOCUS)}
              >
                <ArrowLeft aria-hidden="true" className="over-snow size-7" strokeWidth={2.5} />
              </button>
            )}
            {plan.failed ? (
              <Plain head="No forecast yet" onRetry={retry} />
            ) : !hasStart && data ? (
              <div className="pointer-events-auto grid w-full max-w-sm gap-3">
                <h1 className="text-[1.9rem] leading-none font-bold">Where do you start?</h1>
                <div className="text-foreground">
                  <TownSelect label="Choose a town near you" limit={LIMIT.first} onTown={(s) => plan.setStarts([s])} />
                </div>
                <p className="justify-self-start rounded-md bg-navy px-2 py-1 text-sm">It stays in this browser.</p>
              </div>
            ) : shown ? (
              <h1 className="min-w-0 flex-1">
                <button
                  ref={top}
                  type="button"
                  aria-expanded={isOpen}
                  aria-controls={list}
                  aria-label={spoken(shown, name, minutes) + ". All places"}
                  onClick={() => setOpen(!isOpen)}
                  className={cn("pointer-events-auto block min-h-11 w-full rounded-lg text-left", FOCUS)}
                >
                  <Top shown={shown} name={name} minutes={minutes} isOpen={isOpen} />
                </button>
              </h1>
            ) : (
              <p role="status" className="sr-only">
                Reading the forecasts
              </p>
            )}
          </div>
          {!isOpen && marks && <Gaps key={marks} text={marks} onRetry={isAsking || noMap ? retry : undefined} />}
          {isOpen && data && (
            <Places id={list} lines={linesOf(data.resorts, rows, call, at)} shown={id} isTooOld={isTooOld} onChoose={choose} />
          )}
          {!isOpen && data && hasStart && !waits && (
            <button
              type="button"
              aria-label={name ? "All about " + name : "All about this day"}
              onClick={props.onDetails}
              className={cn("absolute right-3 bottom-3 z-20 grid size-11 place-items-center rounded-full bg-navy lg:right-8 lg:bottom-6", FOCUS)}
            >
              <Info aria-hidden="true" className="size-6" />
            </button>
          )}
        </section>
        <div className="relative z-20 shrink-0 bg-navy px-4 pb-[max(0.5rem,env(safe-area-inset-bottom))]">
          {hasStart && week.length > 0 && (
            <Week week={week} day={day} names={names} onDay={chooseDay} />
          )}
          {props.onBackcountry && (
            <div role="group" aria-label="Side" className="flex justify-center gap-4 text-[17px]">
              <button type="button" aria-pressed="true" className={cn("min-h-11 rounded-lg px-3 font-bold underline decoration-2 underline-offset-[6px]", FOCUS)}>
                Resort
              </button>
              <button type="button" aria-pressed="false" onClick={props.onBackcountry} className={cn("min-h-11 rounded-lg px-3 font-medium text-pale", FOCUS)}>
                Backcountry
              </button>
            </div>
          )}
          <p className="pt-1 text-center text-[11px] leading-snug text-pale">
            {!about && hasDrive && (
              <>
                Drive <Out to="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</Out>.{" "}
              </>
            )}
            {about && (
              <>
                Map <Out to="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</Out>
                {". "}Ground{" "}
                <Out to="https://github.com/tilezen/joerd/blob/master/docs/attribution.md">Terrain Tiles</Out>, USGS
                {about.trees && ", USDA"}.{" "}
              </>
            )}
            Weather <Out to="https://open-meteo.com/">Open-Meteo</Out>, changed.
          </p>
        </div>
      </div>
    </main>
  );
}

function Out({ to, children }: { to: string; children: React.ReactNode }) {
  return (
    <a href={to} target="_blank" rel="noreferrer" className="underline underline-offset-2">
      {children}
    </a>
  );
}

function Plain({ head, onRetry }: { head: string; onRetry(): void }) {
  return (
    <div role="alert" className="pointer-events-auto grid justify-items-start gap-3">
      <h1 className="text-[1.9rem] leading-none font-bold">{head}</h1>
      <button type="button" onClick={onRetry} className={cn("min-h-11 rounded-lg bg-navy px-4 font-bold", FOCUS)}>
        Try again
      </button>
    </div>
  );
}

/** The name, the big number and the drive. All of it is spoken by the button around it. */
function Top(props: { shown: Shown; name: string | null; minutes: number | null; isOpen: boolean }) {
  const { shown, name, minutes } = props;
  const Arrow = props.isOpen ? ChevronUp : ChevronDown;
  const title = shown.state === "home" ? "Stay home" : (name ?? "");
  return (
    <span
      aria-hidden="true"
      className={cn("grid grid-cols-[minmax(0,1fr)_auto] gap-x-3", !props.isOpen && "over-snow")}
    >
      <span className={cn("leading-[1.1] font-bold lg:text-[2.6rem]", title.length > 17 ? "text-[1.3rem]" : title.length > 12 ? "text-[1.5rem]" : "text-[1.9rem]")}>
        {title}
      </span>
      <span className="pt-1 text-right text-xl font-bold whitespace-nowrap lg:text-2xl">
        {known(minutes) && shown.state !== "home" ? driveText(minutes) : ""}
      </span>
      <span data-number className="min-h-20 pt-1 font-bold">
        {shown.state === "closed" ? (
          <span className="text-[3.4rem] leading-none">Closed</span>
        ) : shown.state === "home" || shown.state === "waits" ? null : (
          <>
            <span className="text-[5.5rem] leading-[0.95] font-extrabold tracking-[-0.02em] lg:text-[7.5rem]">
              {known(shown.inches) ? whole(shown.inches) : "\u2013"}
            </span>
            {known(shown.inches) && <span className="pl-2 text-[1.75rem] font-semibold">in</span>}
          </>
        )}
      </span>
      <Arrow className="mt-1 size-9 justify-self-end" strokeWidth={2.5} />
    </span>
  );
}

/** One small mark when something is old or missing. A tap opens one line. */
function Gaps({ text, onRetry }: { text: string; onRetry?(): void }) {
  const [isOpen, setOpen] = useState(false);
  const line = useId();
  return (
    <div className="pointer-events-none relative z-20 mx-auto flex w-full max-w-6xl items-center gap-1 px-3 lg:px-8">
      <button
        type="button"
        aria-label="Something is old or missing"
        aria-expanded={isOpen}
        aria-controls={line}
        onClick={() => setOpen(!isOpen)}
        className={cn("pointer-events-auto grid size-11 shrink-0 place-items-center rounded-full", FOCUS)}
      >
        <span aria-hidden="true" className="grid size-6 place-items-center rounded-full bg-navy text-base leading-none font-bold">
          !
        </span>
      </button>
      <p id={line} role="status" className="pointer-events-auto text-sm">
        {isOpen && (
          <span className="inline-block rounded-md bg-navy px-2.5 py-1.5">
            {text}{" "}
            {onRetry && (
              <button type="button" onClick={onRetry} className={cn("-my-2 min-h-11 rounded px-1 font-bold underline", FOCUS)}>
                Try again
              </button>
            )}
          </span>
        )}
      </p>
    </div>
  );
}

function Places(props: { id: string; lines: Line[]; shown: string | null; isTooOld: boolean; onChoose(id: string): void }) {
  const { lines, isTooOld } = props;
  const all = lines.map((l) => (isTooOld ? null : l.inches));
  return (
    <ul
      id={props.id}
      aria-label="Places"
      className="relative z-20 mx-auto mt-2 min-h-0 w-full max-w-6xl flex-1 overflow-y-auto overscroll-contain px-5 pb-4 lg:px-10"
    >
      {lines.map((line) => {
        const inches = isTooOld ? null : line.inches;
        const isShown = line.id === props.shown;
        const state = line.isClosed ? "closed" : known(inches) ? "place" : "unknown";
        const said = spoken({ date: "", state, id: line.id, inches }, line.name, line.minutes);
        return (
          <li key={line.id}>
            <button
              type="button"
              aria-current={isShown || undefined}
              aria-label={said + (line.isOut && known(line.minutes) ? ", over your limit" : "")}
              onClick={() => props.onChoose(line.id)}
              className={cn(
                "grid min-h-[3.9rem] w-full grid-cols-[9.5rem_minmax(0,1fr)_3.6rem] items-center gap-3 rounded-lg text-left lg:grid-cols-[16rem_minmax(0,1fr)_4rem]",
                isShown ? "text-chosen" : line.isOut || line.isClosed ? "text-pale" : "text-white",
                FOCUS,
              )}
            >
              <span aria-hidden="true">
                <span className={cn("block leading-tight font-bold", line.name.length > 17 ? "text-[15px] tracking-tight whitespace-nowrap" : line.name.length > 15 ? "text-[17px]" : "text-[19px]")}>
                  {line.name}
                </span>
                <span className="block text-sm text-pale">{known(line.minutes) ? driveText(line.minutes) : "\u2013"}</span>
              </span>
              <span aria-hidden="true" className="h-4.5">
                {known(inches) && (
                  <span data-bar className="block h-full min-w-1 rounded-[3px] bg-current" style={{ width: tall(inches, all) + "%" }} />
                )}
              </span>
              <span aria-hidden="true" className={cn("text-right font-bold", line.isClosed ? "text-base" : "text-2xl")}>
                {line.isClosed ? "Closed" : known(inches) ? whole(inches) : "\u2013"}
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

function Week(props: { week: Shown[]; day: string | null; names: Record<string, string>; onDay(date: string): void }) {
  const all = props.week.map((d) => d.inches);
  return (
    <div role="group" aria-label="Days" className="mx-auto grid max-w-3xl auto-cols-fr grid-flow-col pt-3">
      {props.week.map((d) => {
        const isOn = d.date === props.day;
        const name = d.id ? (props.names[d.id] ?? null) : null;
        return (
          <button
            key={d.date}
            type="button"
            aria-pressed={isOn}
            aria-label={longDay(d.date) + ": " + spoken(d, name, null)}
            onClick={() => props.onDay(d.date)}
            className={cn("rounded-lg px-1.5 font-bold", isOn ? "text-chosen" : "text-white", FOCUS)}
          >
            <span aria-hidden="true" className="flex h-33 flex-col items-center justify-end gap-1 lg:h-40">
              <span className={d.state === "closed" ? "text-[11px]" : "text-lg leading-none"}>
                {d.state === "closed" ? "Closed" : d.state === "waits" ? "" : known(d.inches) ? whole(d.inches) : "\u2013"}
              </span>
              <span
                data-bar
                className={cn("block w-full max-w-16 rounded-[5px] transition-[height] duration-300", isOn ? "bg-chosen" : "bg-bar")}
                style={{ height: "calc(3px + " + tall(d.inches, all) * 0.78 + "%)" }}
              />
            </span>
            <span aria-hidden="true" className={cn("block pt-2 pb-1 text-base leading-none", !isOn && "font-medium text-pale")}>
              {isOn ? weekday(d.date) : weekday(d.date)[0]}
            </span>
          </button>
        );
      })}
    </div>
  );
}

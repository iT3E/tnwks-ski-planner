import { ArrowUp, CloudOff, TriangleAlert } from "lucide-react";
import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { After, CreditLine, Differ, Forecast, NotShown, TermLine } from "@/components/day-summary";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Hold } from "@/components/hold";
import { Button } from "@/components/ui/button";
import { useClock } from "@/components/use-clock";
import type { Results } from "@/lib/api";
import { HIGH_HIDDEN } from "@/lib/device-clock";
import { clock, longDay, type Published, summaryTop, type Top } from "@/lib/words";
import { cn } from "@/lib/utils";

type Day = Pick<Results["days"][number], "date" | "summary">;

function PublishedHigh({ rating }: { rating: Published }) {
  return (
    <li className="rounded-xl border-2 border-foreground px-3.5 pt-3 text-[13px] leading-snug">
      {rating.conflict && <Differ />}
      <p className="mb-2 flex gap-2 text-[15px] font-bold">
        <TriangleAlert aria-hidden="true" className="mt-px size-4.5 shrink-0" />
        Published rating: {rating.credit.rating}
      </p>
      {rating.text && <p className="mb-2 text-[15px]">{rating.text}</p>}
      {rating.where.length > 0 && (
        <ul className="mb-2 grid gap-1.5 text-[15px] font-semibold">
          {rating.where.map((where) => (
            <li key={where}>{where}</li>
          ))}
        </ul>
      )}
      <CreditLine credit={rating.credit} />
      {rating.sources.map((s) => (
        <Forecast key={s.name + s.url} url={s.url}>
          {s.name}
        </Forecast>
      ))}
    </li>
  );
}

const HEAD = "text-base font-bold outline-none";
function Part({ head, children }: { head: string; children: ReactNode }) {
  return (
    <div className="grid gap-2">
      <h3 className="text-[13px] font-bold">{head}</h3>
      <ul className="grid gap-2">{children}</ul>
    </div>
  );
}
/** With hidden, the day also had a High that the page can not show with a wrong clock. */
function DayWarnings({ date, parts, hidden }: { date: string; parts: Top; hidden: boolean }) {
  const { published, possible, terms, after } = parts;
  const head = useId();
  return (
    <section aria-labelledby={head + " " + head + "day"} className="grid gap-2">
      <div>
        <h2 id={head} tabIndex={-1} className={HEAD}>
          {hidden || published.length || possible.length
            ? "Avalanche danger: read this first"
            : "Avalanche danger"}
        </h2>
        <p id={head + "day"} className="text-[13px] text-muted-foreground">
          {longDay(date)}
        </p>
      </div>
      {hidden && <p className="text-[15px] leading-snug">{HIGH_HIDDEN}</p>}
      {published.length > 0 && (
        <Part head="Published by the avalanche center">
          {published.map((p) => (
            <PublishedHigh key={p.key} rating={p} />
          ))}
        </Part>
      )}
      {possible.length > 0 && (
        <Part head="Not clear: a rating that we could not use">
          {possible.map((h) => (
            <NotShown key={h.key} held={h} />
          ))}
        </Part>
      )}
      {terms.map((t) => (
        <TermLine key={t.text + t.url} line={t} strong />
      ))}
      {after && <After after={after} />}
    </section>
  );
}

/**
 * In place of a High that the page can not show with a wrong clock. It says no level. It is
 * for a day with no other warning, so that no day has two boxes with the same name.
 */
function HiddenHigh({ date }: { date: string }) {
  const head = useId();
  return (
    <section
      aria-labelledby={head + " " + head + "day"}
      className="rounded-xl border-2 border-foreground px-3.5 py-3"
    >
      <h2 id={head} tabIndex={-1} className={HEAD + " flex gap-2"}>
        <TriangleAlert aria-hidden="true" className="mt-0.5 size-4.5 shrink-0" />
        Avalanche danger: read this first
      </h2>
      <p id={head + "day"} className="text-[13px] text-muted-foreground">
        {longDay(date)}
      </p>
      <p className="mt-1 text-[15px] leading-snug">{HIGH_HIDDEN}</p>
    </section>
  );
}

const NOT_LOADED = "The avalanche information could not be loaded";
const WRONG_CLOCK = "No avalanche ratings: check the clock of this device";

function Missing(props: { head: string; text?: string; links: { name: string; url: string }[] }) {
  const { links } = props;
  const head = useId();
  return (
    <section
      aria-labelledby={head}
      className={cn("rounded-xl border-2 border-foreground px-3.5 pt-3", links.length ? "pb-2" : "pb-3")}
    >
      <h2 id={head} tabIndex={-1} className={HEAD + " flex gap-2"}>
        <TriangleAlert aria-hidden="true" className="mt-0.5 size-4.5 shrink-0" />
        {props.head}
      </h2>
      <p className="mt-1 text-[15px] leading-snug">
        {props.text} There can be a danger that this page does not show. Read the official forecast.
      </p>
      {links.map((l) => (
        <Forecast key={l.url} url={l.url}>
          Official forecast: {l.name}
        </Forecast>
      ))}
    </section>
  );
}

/** How far the box is below the upper edge of what scrolls: the column of a desk, or the window. */
function below(box: Element | null): number {
  const column = box?.closest("[data-column]");
  const edge = column && getComputedStyle(column).overflowY === "auto" ? column.getBoundingClientRect().top : 0;
  return (box?.getBoundingClientRect().top ?? 0) - edge;
}

/**
 * All that has to be read first, for the top of a screen: the published High ratings, those
 * that may be High, and that the avalanche information is missing. It never takes the focus
 * by itself. When something new comes in, a screen reader says so, and a person who has
 * scrolled down gets a button. What is under the finger stays where it is.
 */
export function Warnings(props: {
  days: Day[];
  names: Record<string, string>;
  now: number;
  missing: boolean;
  wrongClock: boolean;
  /** With a wrong clock: the days whose answer had a rating that is or may be High. */
  hiddenHigh: string[];
  links: { name: string; url: string }[];
  /** The results that this is from. With none yet, all that comes in is new. */
  data: Results | null;
  className?: string;
}) {
  const now = useClock(
    props.days.map((d) => d.summary),
    props.now,
  );
  const rows = props.days.flatMap(({ date, summary }) => {
    const parts = summaryTop(summary, now, props.names, date);
    return parts ? [{ date, parts }] : [];
  });
  const box = useRef<HTMLDivElement>(null);
  const hidden = props.days.map((d) => d.date).filter((d) => props.hiddenHigh.includes(d));
  const any = rows.length > 0 || props.missing || props.wrongClock;

  // Without the times of the reads, or each read would make an old warning new.
  const ids = rows.flatMap(({ date, parts }) => [
    ...parts.published.flatMap((p) =>
      (p.text ? [p.text] : p.where).map((w) => [date, "published", w, p.credit.rating].join("|")),
    ),
    ...parts.possible.flatMap((h) => h.where.map((w) => [date, "possible", w, h.text].join("|"))),
  ]);
  if (props.missing) ids.push("missing");
  if (props.wrongClock) ids.push("clock");
  ids.push(...hidden.map((date) => date + "|hidden"));
  const list = JSON.stringify(ids);
  const loaded = props.data !== null;
  const seen = useRef<string[]>(props.data ? ids : []);
  const [news, setNews] = useState({ text: "", turn: 0 });
  const [away, setAway] = useState(false);
  useEffect(() => {
    if (!loaded) return;
    const all = JSON.parse(list) as string[];
    const fresh = all.filter((id) => !seen.current.includes(id));
    seen.current = all;
    if (!all.length) {
      setNews((old) => ({ text: "", turn: old.turn }));
      setAway(false);
    }
    if (!fresh.length) return;
    const text = fresh.every((id) => id === "missing")
      ? "Avalanche information not loaded"
      : fresh.every((id) => id === "missing" || id === "clock")
        ? "Avalanche ratings not shown"
        : "Avalanche warning";
    setNews((old) => ({ text, turn: old.turn + 1 }));
    // After the browser has put the page in its place again.
    const frame = requestAnimationFrame(() =>
      setAway(below(box.current) < 0),
    );
    return () => cancelAnimationFrame(frame);
  }, [list, loaded]);
  useEffect(() => {
    if (!away) return;
    const look = () => {
      if (below(box.current) > -40) setAway(false);
    };
    // Not only the page scrolls, so this listens on the way down.
    document.addEventListener("scroll", look, { capture: true, passive: true });
    return () => document.removeEventListener("scroll", look, { capture: true });
  }, [away]);

  const show = () => {
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    box.current?.querySelector("h2")?.focus({ preventScroll: true });
    box.current?.scrollIntoView({ block: "start", behavior: still ? "auto" : "smooth" });
  };
  return (
    <>
      <Hold on={props.data} />
      <Hold on={list} />
      <p aria-live="polite" data-news className="sr-only">
        {news.text && <span key={news.turn}>{news.text + " at the top of this page"}</span>}
      </p>
      {away && (
        <div className="pointer-events-none fixed inset-x-0 top-[max(0.75rem,env(safe-area-inset-top))] z-50 flex justify-center lg:[[data-column]_&]:left-auto lg:[[data-column]_&]:w-[42.5%]">
          <button
            type="button"
            onClick={show}
            className="pointer-events-auto flex min-h-11 items-center gap-2 rounded-full bg-foreground px-4 text-sm font-bold text-background shadow-lg outline-none focus-visible:ring-3 focus-visible:ring-ring focus-visible:ring-offset-2"
          >
            <TriangleAlert aria-hidden="true" className="size-4" />
            {news.text}
            <ArrowUp aria-hidden="true" className="size-4" />
            <span className="sr-only">: go to the top of this page</span>
          </button>
        </div>
      )}
      <div ref={box} className={cn("scroll-mt-4 gap-5", any ? "grid" : "hidden", props.className)}>
        {props.wrongClock && (
          <Missing
            head={WRONG_CLOCK}
            text="The time on this device and the time of our server are more than 5 minutes apart. So this page can not tell if a rating is still good. Set the clock, and the ratings come back."
            links={props.links}
          />
        )}
        {hidden
          .filter((date) => !rows.some((row) => row.date === date))
          .map((date) => (
            <HiddenHigh key={date} date={date} />
          ))}
        {props.missing && (
          <Missing head={NOT_LOADED} links={props.wrongClock ? [] : props.links} />
        )}
        {rows.map(({ date, parts }) => (
          <DayWarnings key={date} date={date} parts={parts} hidden={hidden.includes(date)} />
        ))}
      </div>
    </>
  );
}

/**
 * The results could not be read. These words hold for all of the results, with or without
 * an avalanche part. With since, the page still has the ones of before.
 */
export function Unread({ since, onRetry }: { since: number | null; onRetry?(): void }) {
  return (
    <Alert className="border-border bg-muted">
      <CloudOff />
      <AlertTitle className="line-clamp-none">
        {since ? "We could not load new results" : "Today's results could not be loaded"}
      </AlertTitle>
      <AlertDescription>
        {since
          ? "The last ones came at " + clock(new Date(since).toISOString()) + ". Things can be different now."
          : "Something can be missing on this screen."}
        {onRetry && (
          <Button className="mt-2 h-11 rounded-xl px-5" onClick={onRetry}>
            Try again
          </Button>
        )}
      </AlertDescription>
    </Alert>
  );
}

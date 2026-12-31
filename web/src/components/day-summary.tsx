import { ChevronDown, Split, TriangleAlert } from "lucide-react";
import { useEffect, useId, useState } from "react";
import type { Results, Summary } from "@/lib/api";
import {
  danger,
  type Held,
  longDay,
  mayBeHigh,
  NO_PLACE,
  type Rating,
  ratingWhere,
  secure,
  sourceText,
  summaryAfter,
  summaryHeld,
  summaryItems,
  summaryRatings,
  summaryUnsourced,
} from "@/lib/words";
import { cn } from "@/lib/utils";

type Item = Summary["items"][number];
type Source = Item["sources"][number];

function SourceLink({ source, children }: { source: Source; children: React.ReactNode }) {
  return (
    <a
      href={source.url}
      target="_blank"
      rel="noreferrer"
      className="underline underline-offset-2 hover:text-foreground"
    >
      {children}
    </a>
  );
}

/**
 * The time, exact at the end of the summary. The clock of the page looks once a minute,
 * and a timer to the end would stop while the device sleeps, so this looks each second.
 */
function useEnd(until: string | null | undefined, now: number): number {
  const [passed, setPassed] = useState(0);
  useEffect(() => {
    const end = Date.parse(until ?? "");
    if (Number.isNaN(end)) return;
    const look = () => {
      if (Date.now() >= end) setPassed(end);
    };
    look();
    const clock = setInterval(look, 1000);
    document.addEventListener("visibilitychange", look);
    window.addEventListener("pageshow", look);
    return () => {
      clearInterval(clock);
      document.removeEventListener("visibilitychange", look);
      window.removeEventListener("pageshow", look);
    };
  }, [until]);
  return Math.max(now, passed);
}

/** The text of the server for the time after good_until, with its links. */
function After({ after }: { after: { text: string; links: string[] } }) {
  return (
    <div>
      <p className="text-[15px] leading-snug font-semibold">{after.text}</p>
      {after.links.map((url) => (
        <Forecast key={url} url={url}>
          Official forecast: {url.replace(/^https:\/\/(www\.)?/, "")}
        </Forecast>
      ))}
    </div>
  );
}

type Day = Pick<Results["days"][number], "date" | "summary">;
function PossibleHigh(props: { day: Day; names: Record<string, string>; now: number }) {
  const { date, summary } = props.day;
  const now = useEnd(summary?.good_until, props.now);
  const head = useId();
  if (!mayBeHigh(summary)) return null;
  const { high } = summaryHeld(summary, now, props.names);
  const after = summaryAfter(summary, now);
  if (!high.length && !after) return null;
  return (
    <section aria-labelledby={head + " " + head + "day"} className="grid gap-2">
      <div>
        <h2 id={head} className="text-base font-bold">
          {high.length ? "Avalanche danger: read this first" : "Avalanche danger"}
        </h2>
        <p id={head + "day"} className="text-[13px] text-muted-foreground">
          {longDay(date)}
        </p>
      </div>
      {high.length > 0 && (
        <ul className="grid gap-2">
          {high.map((h) => (
            <NotShown key={h.key} held={h} />
          ))}
        </ul>
      )}
      {after && <After after={after} />}
    </section>
  );
}
/**
 * The ratings that may be High, for the top of a screen. After good_until the text of the
 * server stands there in their place. It never takes the focus.
 */
export function PossibleHighs(props: { days: Day[]; names: Record<string, string>; now: number }) {
  return props.days.map((day) => (
    <PossibleHigh key={day.date} day={day} names={props.names} now={props.now} />
  ));
}

/**
 * The sentences of the server about this day, each with its sources, and the ratings. Those
 * that may be High are in PossibleHighs, and nothing of them is here a second time.
 */
export function DaySummary(props: {
  summary: Summary | null | undefined;
  names: Record<string, string>;
  now: number;
  /** The day in words, when the page around does not say it. */
  day?: string;
  /** A resort is open. The weather gives way to it, and the avalanche ratings never do. */
  opened?: boolean;
}) {
  const { summary, names, day, opened } = props;
  const now = useEnd(summary?.good_until, props.now);
  const head = useId();
  const items = summaryItems(summary, now).filter((item) => !opened || danger(item));
  const unsourced = opened ? 0 : summaryUnsourced(summary, now);
  const { list: ratings, missing } = summaryRatings(summary, now);
  const { other } = summaryHeld(summary, now, names);
  const after = mayBeHigh(summary) ? null : summaryAfter(summary, now);
  if (!summary) return null;
  if (!(items.length || unsourced || ratings.length || missing || other.length || after))
    return null;
  const more = summary.more_conflicts;
  return (
    <section aria-labelledby={head} className="border-t pt-4">
      <h2 id={head} className="text-sm font-bold">
        {summary.label}
        {day && ", " + day}
      </h2>
      {after && (
        <div className="mt-2">
          <After after={after} />
        </div>
      )}
      {items.length > 0 && (
        <ul className="mt-1 divide-y">
          {items.map((item) => (
            <Sentence key={item.text} item={item} names={names} />
          ))}
        </ul>
      )}
      {unsourced > 0 && (
        <p className="mt-1 text-[13px] text-muted-foreground">
          {unsourced === 1
            ? "1 line is not shown, because its source is missing."
            : unsourced + " lines are not shown, because their sources are missing."}
        </p>
      )}
      {more > 0 && items.length > 0 && !opened && (
        <p className="mt-1 text-[13px] text-muted-foreground">
          The forecasts or reports differ in {more} more {more === 1 ? "case" : "cases"}. Open a
          resort to compare its numbers.
        </p>
      )}
      {other.length > 0 && (
        <div className="mt-3 grid gap-2">
          <h3 className="text-[13px] font-bold">Avalanche ratings that we cannot show</h3>
          <ul className="grid gap-2">
            {other.map((h) => (
              <NotShown key={h.key} held={h} />
            ))}
          </ul>
        </div>
      )}
      {(ratings.length > 0 || missing > 0) && (
        <div className="mt-3 grid gap-2">
          <h3 className="text-[13px] font-bold">Published avalanche ratings</h3>
          {ratings.length > 0 && (
            <ul className="grid gap-2">
              {ratings.map((r) => (
                <OtherRating
                  key={[r.zone, r.band, ...r.places, r.credit.line].join()}
                  rating={r}
                  names={names}
                />
              ))}
            </ul>
          )}
          {missing > 0 && (
            <p className="text-[13px] leading-snug">
              {missing === 1 ? "1 published rating is" : missing + " published ratings are"} not
              shown, because the credit is not complete. Read the forecast of the avalanche center.
            </p>
          )}
        </div>
      )}
    </section>
  );
}

function Forecast({ url, children }: { url: string; children: React.ReactNode }) {
  return (
    <a
      href={url}
      target="_blank"
      rel="noreferrer"
      className="flex min-h-11 w-fit items-center font-semibold break-all text-blue underline underline-offset-2"
    >
      {children}
    </a>
  );
}

/**
 * A rating that may not show. The texts are those of the server, and nothing here says
 * the rating. One that may be High has a mark, a frame and the warning in bold.
 */
function NotShown({ held }: { held: Held }) {
  const source = sourceText(held.source);
  // Most often it is the page of the official forecast, and that link is here already.
  const link = held.source?.url;
  return (
    <li
      className={cn(
        "rounded-xl px-3.5 pt-3 text-[13px] leading-snug",
        held.may_be_high ? "border-2 border-foreground" : "bg-muted",
        !held.official_forecast && "pb-3",
      )}
    >
      {held.text && (
        <p className="mb-2 flex gap-2 text-[15px] font-bold">
          <TriangleAlert aria-hidden="true" className="mt-px size-4.5 shrink-0" />
          {held.text}
        </p>
      )}
      <ul className="grid gap-1.5 text-[15px] leading-snug font-semibold">
        {held.where.map((where) => (
          <li key={where}>{where}</li>
        ))}
      </ul>
      <p className="mt-1 text-[15px]">{held.call}</p>
      <ul className="mt-1 list-disc pl-4">
        {held.reasons.map((r) => (
          <li key={r.code + r.text}>{r.text}</li>
        ))}
      </ul>
      {source && <p className="mt-2">{source}</p>}
      {secure(link) && link !== held.official_forecast && (
        <Forecast url={link}>Read the source</Forecast>
      )}
      {held.official_forecast ? (
        <Forecast url={held.official_forecast}>Read the official forecast</Forecast>
      ) : (
        <p className="mt-2">We have no link to the official forecast.</p>
      )}
    </li>
  );
}

/** The line of the server and the link, always in sight. No color judges a rating. */
function CreditLine({ credit }: { credit: Rating["credit"] }) {
  return (
    <div className="text-[13px] leading-snug">
      <p>{credit.line}</p>
      {credit.ours && <p className="mt-1">{credit.ours}</p>}
      <a
        href={credit.url}
        target="_blank"
        rel="noreferrer"
        className="inline-flex min-h-11 items-center font-semibold text-blue underline underline-offset-2"
      >
        Read the forecast of {credit.center}
      </a>
    </div>
  );
}

function OtherRating({ rating, names }: { rating: Rating; names: Record<string, string> }) {
  const places = rating.places.map((id) => names[id] ?? id);
  const where = ratingWhere(rating, places) || NO_PLACE;
  return (
    <li className="rounded-xl bg-muted px-3.5 pt-2.5">
      {rating.conflict && <Differ />}
      <p className="text-[15px] font-semibold">
        {where + ": "}
        {rating.credit.rating}
      </p>
      <CreditLine credit={rating.credit} />
    </li>
  );
}

function Differ() {
  return (
    <span className="mb-1 flex items-center gap-1.5 text-[13px] font-bold text-amber-900">
      <Split aria-hidden="true" className="size-3.5" />
      Sources differ
    </span>
  );
}

function Sentence({ item, names }: { item: Item; names: Record<string, string> }) {
  const [open, setOpen] = useState(false);
  const [first, ...rest] = item.sources;
  if (!first) return null;
  const places = [...new Set(item.sources.map((s) => s.place))];
  return (
    <li className="pt-3 pb-1">
      {item.conflict && <Differ />}
      <p className="text-[15px] leading-snug">{item.text}</p>
      {item.credit && (
        <div className="mt-2 rounded-xl bg-muted px-3.5 pt-2.5">
          <CreditLine credit={item.credit} />
        </div>
      )}
      <div className="flex min-h-11 flex-wrap items-center justify-between gap-x-3 text-[13px] text-muted-foreground">
        {!open && (
          <p>
            <SourceLink source={first}>{first.name}</SourceLink>
          </p>
        )}
        {rest.length > 0 && (
          <button
            type="button"
            aria-expanded={open}
            onClick={() => setOpen(!open)}
            className="-mr-2 flex min-h-11 items-center gap-1 rounded-lg px-2 font-semibold hover:text-foreground"
          >
            {open ? "Fewer sources" : rest.length + " more " + (rest.length === 1 ? "source" : "sources")}
            <ChevronDown aria-hidden="true" className={cn("size-4", open && "rotate-180")} />
          </button>
        )}
      </div>
      {open && (
        <ul className="grid gap-2 pb-3 text-[13px] leading-relaxed text-muted-foreground">
          {places.map((place) => (
            <li key={place}>
              <p>
                {names[place] && <b className="text-foreground">{names[place]}: </b>}
                {item.sources
                  .filter((s) => s.place === place)
                  .map((s, i) => (
                    <span key={s.url + s.name}>
                      {i > 0 && "; "}
                      <SourceLink source={s}>{s.name}</SourceLink>
                    </span>
                  ))}
              </p>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

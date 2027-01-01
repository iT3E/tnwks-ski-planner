import { ChevronDown, Split, TriangleAlert } from "lucide-react";
import { useId, useState } from "react";
import { useClock } from "@/components/use-clock";
import type { Summary } from "@/lib/api";
import {
  danger,
  hasTop,
  type Held,
  type HeldPart,
  NO_PLACE,
  type OutOfTerm,
  type Rating,
  ratingWhere,
  secure,
  sourceText,
  summaryAfter,
  summaryHeld,
  summaryItems,
  summaryRatings,
  summaryTerms,
  summaryUnsourced,
  terrainClasses,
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

/** The text of the server for the time after good_until, with its links. */
export function After({ after }: { after: { text: string; links: string[] } }) {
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

/** A rating that is outside of its own valid time. The line does not say the rating. */
export function TermLine({ line, strong }: { line: OutOfTerm; strong?: boolean }) {
  return (
    <div
      className={cn(
        "rounded-xl px-3.5 pt-3 leading-snug",
        strong ? "border-2 border-foreground text-[15px]" : "bg-muted text-[13px]",
        !line.url && "pb-3",
      )}
    >
      <p>{line.text}</p>
      {line.url && <Forecast url={line.url}>Read the official forecast</Forecast>}
    </div>
  );
}

/**
 * The sentences of the server about this day, each with its sources, and the ratings. Those
 * that are or may be High are in Warnings, and nothing of them is here a second time.
 */
export function DaySummary(props: {
  date: string;
  summary: Summary | null | undefined;
  names: Record<string, string>;
  now: number;
  /** In place of the label of the server, when only the ratings are here. */
  title?: string;
  /** The day in words, when the page around does not say it. */
  day?: string;
  /** A resort is open. The weather gives way to it, and the avalanche ratings never do. */
  opened?: boolean;
}) {
  const { date, summary, names, day, opened } = props;
  const now = useClock([summary], props.now);
  const head = useId();
  const items = summaryItems(summary, now, date).filter((item) => !opened || danger(item));
  const unsourced = opened ? 0 : summaryUnsourced(summary, now);
  const { list: ratings, missing } = summaryRatings(summary, now, date);
  const { other } = summaryHeld(summary, now, names, date);
  const terms = summaryTerms(summary, now, date).other;
  const after = hasTop(summary) ? null : summaryAfter(summary, now);
  if (!summary) return null;
  const lines = items.length || unsourced || other.length || terms.length;
  if (!(lines || ratings.length || missing || after)) return null;
  const more = summary.more_conflicts;
  return (
    <section aria-labelledby={head} className="border-t pt-4">
      <h2 id={head} className="text-sm font-bold">
        {props.title ?? summary.label}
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
      {terms.length > 0 && (
        <div className="mt-3 grid gap-2">
          {terms.map((t) => (
            <TermLine key={t.text + t.url} line={t} />
          ))}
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

export function Forecast({ url, children }: { url: string; children: React.ReactNode }) {
  return (
    <a
      href={url}
      target="_blank"
      rel="noreferrer"
      className="flex min-h-11 w-fit items-center font-semibold [overflow-wrap:anywhere] text-blue underline underline-offset-2"
    >
      {children}
    </a>
  );
}

/**
 * A rating that may not show. The texts are those of the server, and nothing here says
 * the rating. One that may be High has a mark, a frame and the warning in bold.
 */
export function NotShown({ held }: { held: Held }) {
  const { parts } = held;
  const many = parts.length > 1;
  const says = (
    <>
      <p className="mt-1 text-[15px]">{held.call}</p>
      <ul className="mt-1 list-disc pl-4">
        {held.reasons.map((r) => (
          <li key={r.code + r.text}>{r.text}</li>
        ))}
      </ul>
      {held.notOut && <p className="mt-2 font-semibold">{held.notOut}</p>}
    </>
  );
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
      {/* With many sources, what counts for all of the places comes before them. */}
      {many && says}
      {parts.map((part) => (
        <div key={part.key} className={cn(many && "mt-3 border-t border-border pt-3")}>
          <ul className="grid gap-1.5 text-[15px] leading-snug font-semibold">
            {part.where.map((where) => (
              <li key={where}>{where}</li>
            ))}
          </ul>
          {!many && says}
          {part.notOut && <p className="mt-1 font-semibold">{part.notOut}</p>}
          <HeldSource source={part.source} official={held.official_forecast} />
        </div>
      ))}
      {held.official_forecast ? (
        <Forecast url={held.official_forecast}>Read the official forecast</Forecast>
      ) : (
        <p className="mt-2">We have no link to the official forecast.</p>
      )}
    </li>
  );
}
function HeldSource({ source, official }: { source: HeldPart["source"]; official: string | null }) {
  const text = sourceText(source);
  // Most often it is the page of the official forecast, and that link is in the box already.
  const link = source?.url;
  return (
    <>
      {text && <p className="mt-2">{text}</p>}
      {secure(link) && link !== official && <Forecast url={link}>Read the source</Forecast>}
    </>
  );
}

/** Our class, and never without the notice on the slope above and the two notes. */
function Classes({ credit }: { credit: Rating["credit"] }) {
  const classes = terrainClasses(credit);
  const many = classes.length > 1 || !!credit.terrain;
  return (
    <>
      {classes.map((c) => (
        <div key={c.place} className="mb-2.5 grid gap-1 border-b border-border pb-2.5">
          {many && <p className="font-semibold">{c.name}</p>}
          <p className="text-[15px] font-semibold">{c.text}</p>
          {c.notice && (
            <div className="flex gap-2">
              <TriangleAlert aria-hidden="true" className="mt-px size-4.5 shrink-0" />
              <p className="text-[15px] leading-snug font-bold">{c.notice}</p>
            </div>
          )}
          {c.no_rank.map((reason) => (
            <p key={reason}>{reason}</p>
          ))}
          <p>{c.notes.join(". ")}.</p>
          <p>{c.ours}.</p>
        </div>
      ))}
    </>
  );
}

/** The line of the server and the link, always in sight. No color judges a rating. */
export function CreditLine({ credit }: { credit: Rating["credit"] }) {
  return (
    <div className="text-[13px] leading-snug">
      {credit.terrain && <p className="mb-1 font-semibold">{credit.terrain}</p>}
      <Classes credit={credit} />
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

export function Differ() {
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

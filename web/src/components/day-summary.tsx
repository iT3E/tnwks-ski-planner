import { ChevronDown, Split } from "lucide-react";
import { useState } from "react";
import type { Summary } from "@/lib/api";
import { summaryItems } from "@/lib/words";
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

/** The sentences of the server about this day, each with its sources. */
export function DaySummary(props: {
  summary: Summary | null | undefined;
  names: Record<string, string>;
  now: number;
}) {
  const { summary, names, now } = props;
  const items = summaryItems(summary, now);
  if (!summary || !items.length) return null;
  const more = summary.more_conflicts;
  return (
    <section aria-labelledby="summary-head" className="border-t pt-4">
      <h2 id="summary-head" className="text-sm font-bold">
        {summary.label}
      </h2>
      <ul className="mt-1 divide-y">
        {items.map((item) => (
          <Sentence key={item.text} item={item} names={names} />
        ))}
      </ul>
      {more > 0 && (
        <p className="mt-1 text-[13px] text-muted-foreground">
          The forecasts or reports differ in {more} more {more === 1 ? "case" : "cases"}. Open a
          resort to compare its numbers.
        </p>
      )}
    </section>
  );
}

function Sentence({ item, names }: { item: Item; names: Record<string, string> }) {
  const [open, setOpen] = useState(false);
  const [first, ...rest] = item.sources;
  if (!first) return null;
  const places = [...new Set(item.sources.map((s) => s.place))];
  return (
    <li className="pt-3 pb-1">
      {item.conflict && (
        <span className="mb-1 flex items-center gap-1.5 text-[13px] font-bold text-amber-900">
          <Split aria-hidden="true" className="size-3.5" />
          Sources differ
        </span>
      )}
      <p className="text-[15px] leading-snug">{item.text}</p>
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

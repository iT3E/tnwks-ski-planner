import { ArrowLeft, CircleHelp, ExternalLink, Snowflake, Thermometer, TriangleAlert, Wind } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Forecasts } from "@/components/forecasts";
import { Section } from "@/components/sides";
import { Badge } from "@/components/ui/badge";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Why } from "@/components/why";
import type { Call, Resort, Results, Row, Start } from "@/lib/api";
import {
  confidenceText,
  duration,
  feet,
  inches,
  known,
  liftsOpen,
  longDay,
  NO_PICK,
  noneOpen,
  spokenDuration,
  standing,
  WORTH_IN,
} from "@/lib/words";
import { cn } from "@/lib/utils";

function Fact(props: { value: string | null; spoken?: string; label: string }) {
  return (
    <div>
      <dt className="sr-only">{props.label}</dt>
      <dd>
        <span
          className={cn(
            "block text-[27px] leading-tight font-bold tracking-tight",
            props.value === null && "text-muted-foreground",
          )}
        >
          <span aria-hidden={props.spoken ? "true" : undefined}>{props.value ?? "?"}</span>
          {props.spoken && <span className="sr-only">{props.spoken}</span>}
        </span>
        <span aria-hidden="true" className="text-[15px] leading-snug text-muted-foreground">
          {props.label}
        </span>
      </dd>
    </div>
  );
}

export function PickPanel(props: {
  data: Results;
  day: string;
  resort: Resort;
  row: Row;
  /** Null when there is no start yet. */
  call: Call | null;
  /** A person opened this resort, and it did not come from the call. */
  opened: boolean;
  onBack(): void;
  busy: boolean;
  now: number;
  names: Record<string, string>;
  starts: Start[];
}) {
  const { call, row, resort, data, now, opened } = props;
  const picked = call !== null && call.pick === resort.id;
  const [head, why] = !call || call.reason === "pick" ? ["", ""] : NO_PICK[call.reason];
  // The list is far below, so the focus goes to the name of the opened resort.
  const title = useRef<HTMLHeadingElement>(null);
  // A person who opens a resort wants its details, and the pick keeps them a tap away.
  const [isOpen, setOpen] = useState(opened);
  useEffect(() => {
    setOpen(opened);
    if (opened) title.current?.focus({ preventScroll: true });
  }, [opened, resort.id]);
  const minutes = call?.drives[0]?.minutes?.[resort.id] ?? null;
  const none = noneOpen(row.report, data.report_old_after_hours, now);
  const open = liftsOpen(row.report, data.report_old_after_hours, now);
  const host = new URL(row.report.url).hostname.replace(/^www\./, "");
  return (
    <div
      aria-busy={props.busy}
      className={cn("grid gap-5 transition-opacity", props.busy && "opacity-55")}
    >
      <header>
        {opened && (
          <button
            type="button"
            onClick={props.onBack}
            className="-mt-2 -ml-2 mb-1 flex min-h-11 items-center gap-1.5 rounded-xl px-2 text-sm font-semibold text-blue outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            <ArrowLeft aria-hidden="true" className="size-4" />
            {call?.pick ? "Back to the pick" : "Back"}
          </button>
        )}
        <p className="flex items-center justify-between gap-2 text-[15px] font-medium text-muted-foreground">
          {picked ? "Best pick for " : ""}
          {longDay(props.day)}
          <Badge variant="outline" className="ml-auto text-muted-foreground">
            Test version
          </Badge>
        </p>
        <h1
          ref={title}
          tabIndex={-1}
          className="mt-1 text-[2.15rem] leading-[1.03] font-extrabold tracking-[-0.03em] text-balance outline-none"
        >
          {picked || opened ? resort.name : head}
        </h1>
        <p className="mt-2 text-[17px] leading-snug text-muted-foreground">
          {picked ? (
            <>
              <strong className="font-bold text-foreground capitalize">{call.confidence}</strong>{" "}
              confidence. {confidenceText(call)}
            </>
          ) : opened ? (
            standing(call, resort.id, props.names)
          ) : (
            why
          )}
          {!opened && call?.reason === "no_resort_in_limits" && call.nearest && (
            <> The nearest is {props.names[call.nearest]}.</>
          )}
        </p>
      </header>

      {none && (
        <Alert className="border-destructive/30 bg-destructive/5 text-destructive">
          <TriangleAlert />
          <AlertDescription className="font-medium text-destructive">{none}</AlertDescription>
        </Alert>
      )}

      {!picked && !opened && (
        <h2 className="-mb-2 border-t pt-4 text-base font-bold">
          {known(row.median_in) && row.median_in >= WORTH_IN ? "Most new snow: " : "Nearest: "}
          {resort.name}
        </h2>
      )}
      <dl className="grid grid-cols-[1.2fr_1.1fr_1fr] gap-3 border-b pb-4">
        <Fact
          value={known(row.median_in) ? inches(row.median_in) + " in" : null}
          spoken={known(row.median_in) ? inches(row.median_in) + " inches" : "not known"}
          label="new snow by 7 AM"
        />
        <Fact
          value={known(minutes) ? duration(minutes) : null}
          spoken={known(minutes) ? spokenDuration(minutes) : "not known"}
          label="your drive"
        />
        <Fact
          value={
            picked
              ? call.backers.length + " of " + call.votes_arrived
              : row.votes_arrived + " of 5"
          }
          label={picked ? "forecasts agree" : "forecasts here"}
        />
      </dl>

      <a
        href={row.report.url}
        target="_blank"
        rel="noreferrer"
        className="flex min-h-11 items-center gap-2.5 rounded-xl bg-muted px-3.5 py-2.5 text-sm outline-none hover:bg-accent focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        <CircleHelp aria-hidden="true" className="size-5 shrink-0 text-muted-foreground" />
        <span>
          <strong className="font-bold">{open ?? "Open lifts not known."}</strong>{" "}
          <span className="text-muted-foreground">See {host}</span>
        </span>
        <ExternalLink aria-label="Opens the page of the resort" className="ml-auto size-4 shrink-0 text-muted-foreground" />
      </a>

      <Section
        id="forecasts"
        name="Each forecast"
        answer={
          picked
            ? call.backers.length + " of " + call.votes_arrived + " forecasts agree on this pick"
            : row.votes_arrived + " of 5 forecasts are here"
        }
        isOpen={isOpen}
        onOpen={setOpen}
      >
        <Forecasts row={row} backers={picked ? call.backers : null} />
        <ul className="mt-4 mb-5 flex flex-wrap gap-x-5 gap-y-2 text-[15px] text-muted-foreground [&_svg]:size-4 [&>li]:flex [&>li]:items-center [&>li]:gap-1.5">
          {known(row.temp_f) && (
            <li>
              <Thermometer aria-hidden="true" />
              {Math.round(row.temp_f)} °F
            </li>
          )}
          {known(row.wind_mph) && (
            <li>
              <Wind aria-hidden="true" />
              Wind to {Math.round(row.wind_mph)} mph
            </li>
          )}
          {known(row.snow_line_ft) && (
            <li>
              <Snowflake aria-hidden="true" />
              Snow above {feet(row.snow_line_ft)}
            </li>
          )}
        </ul>
        <Why
          key={props.day + resort.id}
          data={data}
          resort={resort}
          row={row}
          call={call}
          starts={props.starts}
          now={now}
          names={props.names}
        />
      </Section>
    </div>
  );
}

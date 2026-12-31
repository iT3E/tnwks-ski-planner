import { ChevronDown, ExternalLink } from "lucide-react";
import type { ReactNode } from "react";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { CENTERS, type Call, type Resort, type Results, type Row, type Start } from "@/lib/api";
import { cn } from "@/lib/utils";
import {
  bestOf,
  heights,
  lessSnow,
  link,
  openHead,
  otherLimit,
  type Part,
  reportFacts,
  runText,
  snowText,
  stateText,
  votesHead,
} from "@/lib/why";
import { ago, CENTER_NAMES, clock, duration, feet, inches, known } from "@/lib/words";

/** One reason. A tap opens its numbers, and "Source" in there says where they are from. */
function Reason(props: { head: string; text: string; children: ReactNode; source?: ReactNode }) {
  return (
    <Collapsible className="border-t first:border-t-0">
      <CollapsibleTrigger className="group/why flex min-h-14 w-full items-center justify-between gap-3 rounded-lg py-2.5 text-left outline-none focus-visible:ring-3 focus-visible:ring-ring/50">
        <span>
          <span className="block text-[15px] leading-snug font-bold">{props.head}</span>
          <span className="mt-0.5 block text-[13px] leading-snug text-muted-foreground">
            {props.text}
          </span>
        </span>
        <ChevronDown
          aria-hidden="true"
          className="size-4 shrink-0 text-muted-foreground transition-transform group-data-[state=open]/why:rotate-180"
        />
      </CollapsibleTrigger>
      <CollapsibleContent className="grid gap-3 pb-3 text-sm">
        {props.children}
        {props.source && (
          <Collapsible className="rounded-xl bg-muted px-3.5">
            <CollapsibleTrigger className="group/source flex min-h-11 w-full items-center justify-between gap-2 rounded-lg text-left text-[13px] font-semibold outline-none focus-visible:ring-3 focus-visible:ring-ring/50">
              Source
              <ChevronDown
                aria-hidden="true"
                className="size-4 text-muted-foreground transition-transform group-data-[state=open]/source:rotate-180"
              />
            </CollapsibleTrigger>
            <CollapsibleContent className="grid gap-3 pb-3 text-[13px] leading-snug">
              {props.source}
            </CollapsibleContent>
          </Collapsible>
        )}
      </CollapsibleContent>
    </Collapsible>
  );
}

function Out({ url, children }: { url: string | null | undefined; children?: ReactNode }) {
  const safe = link(url);
  if (!safe) return null;
  return (
    <a
      href={safe}
      target="_blank"
      rel="noreferrer"
      className="-my-2 inline-flex min-h-11 items-center gap-1.5 rounded-lg font-semibold text-blue outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
    >
      {children ?? new URL(safe).hostname.replace(/^www\./, "")}
      <ExternalLink aria-label="Opens another site" className="size-3.5" />
    </a>
  );
}

function Lines({ rows }: { rows: [string, string][] }) {
  return (
    <dl className="grid gap-1.5">
      {rows.map(([name, value]) => (
        <div key={name} className="flex items-baseline justify-between gap-4">
          <dt className="text-muted-foreground">{name}</dt>
          <dd className="text-right font-semibold">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

const Soft = ({ children }: { children: ReactNode }) => (
  <p className="text-[13px] leading-snug text-muted-foreground">{children}</p>
);

/** Each forecast here as a dot, with the best value of the same center as a line. */
function Votes({ row, call, floor }: { row: Row; call: Call | null; floor: number }) {
  const backers = call?.ranking.find((r) => r.id === row.id)?.backers ?? [];
  const values = CENTERS.map((c) => row.votes[c]?.snow_in ?? null);
  const best = CENTERS.map((c) => bestOf(call, c));
  const top = Math.max(2, ...values.filter(known), ...best.filter(known));
  const left = (v: number) => (Math.min(v, top) / top) * 100 + "%";
  return (
    <>
      <ul className="grid gap-2.5">
        {CENTERS.map((center, i) => {
          const value = values[i] ?? null;
          const high = best[i] ?? null;
          const backs = backers.includes(center);
          return (
            <li key={center} className="grid grid-cols-[4.5rem_1fr_4rem] items-center gap-3">
              <span>{CENTER_NAMES[center].short}</span>
              <span aria-hidden="true" className="relative mx-1.5 h-4">
                <i className="absolute inset-x-0 top-1/2 h-px bg-border" />
                {known(high) && (
                  <i
                    className="absolute inset-y-0 w-0.5 -translate-x-1/2 rounded bg-foreground/70"
                    style={{ left: left(high) }}
                  />
                )}
                {known(value) && (
                  <i
                    className={cn(
                      "absolute top-1/2 size-3 -translate-1/2 rounded-full border-2 border-blue",
                      backs ? "bg-blue" : "bg-background",
                    )}
                    style={{ left: left(value) }}
                  />
                )}
              </span>
              <span className="text-right font-semibold">
                {known(value) ? inches(value) + " in" : "none"}
                <span className="sr-only">
                  {known(high) && ", its best in your limit is " + inches(high) + " inches"}
                  {backs && ", backs this resort"}
                </span>
              </span>
            </li>
          );
        })}
      </ul>
      <Soft>
        {call
          ? "The dot is the new snow here. The line is the best that the same forecast gives a resort in your limit. A full dot backs this resort. A forecast with less than " +
            inches(floor) +
            " in at its best resort backs none."
          : "The dot is the new snow here. Add your start to compare it with the other resorts."}
      </Soft>
      {call?.pick === row.id && call.confidence_before_steps && call.confidence_before_steps !== call.confidence && (
        <Soft>
          The forecasts alone give {call.confidence_before_steps} confidence. Each thing that we
          cannot check takes it one step down.
        </Soft>
      )}
    </>
  );
}

function VoteSources({ row, now }: { row: Row; now: number }) {
  return CENTERS.map((center) => {
    const vote = row.votes[center];
    return (
      <section key={center} className="border-t pt-2.5 first:border-t-0 first:pt-0">
        <h4 className="mb-1 font-bold">{CENTER_NAMES[center].long}</h4>
        {vote ? (
          <>
            <Lines
              rows={[
                ["Model", vote.model],
                ["Model run", runText(vote, now)],
                ["Our read", clock(vote.read_at) + ", " + ago(vote.read_at, now)],
              ]}
            />
            {vote.source_time_basis === "run_before" && (
              <Soft>From the run before. The newest one does not reach this day.</Soft>
            )}
            <Out url={vote.url} />
          </>
        ) : (
          <Soft>No value for this day.</Soft>
        )}
      </section>
    );
  });
}

function Heights({ resort, row }: { resort: Resort; row: Row }) {
  const list = heights(resort, row);
  const top = Math.max(1, ...list.map((h) => h.snow).filter(known));
  return (
    <>
      <ul className="grid gap-2">
        {list.map((h) => (
          <li key={h.name} className="grid grid-cols-[7.5rem_1fr_4rem] items-center gap-3">
            <span>
              {h.name} <span className="text-[13px] text-muted-foreground">{feet(h.ft)}</span>
            </span>
            <span aria-hidden="true" className="h-2.5 overflow-hidden rounded-full bg-muted">
              {known(h.snow) && (
                <i
                  className="block h-full rounded-full bg-blue"
                  style={{ width: (h.snow / top) * 100 + "%" }}
                />
              )}
            </span>
            <span className="text-right font-semibold">
              {known(h.snow) ? inches(h.snow) + " in" : "not known"}
            </span>
          </li>
        ))}
      </ul>
      <Soft>
        The middle height has the forecasts. The top and the base are our estimate from the
        temperature.
        {known(row.snow_line_ft) && " Rain turns to snow near " + feet(row.snow_line_ft) + "."}
        {known(row.snow_line_ft) && row.snow_line_ft > resort.base_ft && " Rain is likely at the base."}
      </Soft>
    </>
  );
}

function Changes({ head, parts }: { head: string; parts: Part[] }) {
  if (!parts.length) return null;
  return (
    <section>
      <h4 className="mb-1.5 text-[13px] font-bold">{head}</h4>
      <ul className="grid gap-1">
        {parts.map((p) => (
          <li
            key={p.what}
            className={cn(
              "flex items-baseline justify-between gap-4 rounded-lg px-2.5 py-1.5",
              p.now ? "bg-muted" : "",
            )}
          >
            <span className="text-muted-foreground">
              {p.what}
            </span>
            <strong className="text-right font-semibold">{p.answer}</strong>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Behind the call: each reason, then its numbers, then the source of each number. */
export function Why(props: {
  data: Results;
  resort: Resort;
  row: Row;
  call: Call | null;
  starts: Start[];
  now: number;
  names: Record<string, string>;
}) {
  const { data, resort, row, call, starts, now, names } = props;
  const picked = call?.pick === resort.id;
  const minutes = call?.drives[0]?.minutes?.[resort.id] ?? null;
  const report = reportFacts(row.report, data.report_old_after_hours, now);
  const snow = picked && call ? lessSnow(call, names) : [];
  const limit = starts[0]?.limit_min;
  const limits = picked && call && known(limit) ? otherLimit(call, limit, names) : [];
  const backers = call?.ranking.find((r) => r.id === resort.id)?.backers ?? [];
  return (
    <section aria-label={"Why " + resort.name}>
      <h2 className="mb-1 text-base font-bold">{picked ? "Why this pick" : "Behind the numbers"}</h2>
      <Reason
        head={votesHead(call, row)}
        text={
          backers.length
            ? backers.map((c) => CENTER_NAMES[c].short).join(", ")
            : "See each forecast and its source"
        }
        source={<VoteSources row={row} now={now} />}
      >
        <Votes row={row} call={call} floor={data.floor_in} />
      </Reason>
      <Reason
        head={known(row.median_in) ? inches(row.median_in) + " in of new snow by 7 AM" : "New snow not known"}
        text={snowText(call, row, resort.mid_ft)}
        source={
          <>
            <Lines
              rows={[
                ["Forecasts read", clock(data.run_at) + ", " + ago(data.run_at, now)],
                ["Temperature", known(row.temp_f) ? Math.round(row.temp_f) + " °F" : "not known"],
                ["Strongest wind", known(row.wind_mph) ? Math.round(row.wind_mph) + " mph" : "not known"],
                ["Snow line", known(row.snow_line_ft) ? feet(row.snow_line_ft) : "not known"],
              ]}
            />
            <Soft>Temperature and wind are the middle of the forecasts. The snow line is our estimate.</Soft>
            <Out url="https://open-meteo.com/en/docs" />
          </>
        }
      >
        <Heights resort={resort} row={row} />
      </Reason>
      {call && (
        <Reason
          head={known(minutes) ? duration(minutes) + " drive" : "Drive not known"}
          text={
            (starts.length > 1 || !known(limit)
              ? "From your first start: "
              : "Your limit is " + duration(limit) + ": ") +
            stateText(call.drives[0]?.state[resort.id])
          }
          source={
            <>
              <p>
                Our own router, with the date and the hour of the trip. Your start goes to it for one
                answer and is not kept.
              </p>
              <Out url="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</Out>
            </>
          }
        >
          <Lines
            rows={starts.slice(0, call.drives.length).map((s, i) => [
              i + 1 + ". " + s.name + ", limit " + duration(s.limit_min),
              stateText(call.drives[i]?.state[resort.id]),
            ])}
          />
        </Reason>
      )}
      <Reason
        head={openHead(row.report)}
        text="The report of the resort, and the snow station"
        source={
          <>
            <Out url={row.report.url} />
            {row.report.fields.read_at && (
              <Lines rows={[["Our read of the report", clock(row.report.fields.read_at)]]} />
            )}
            {row.station && (
              <>
                <Lines rows={[["Snow station, measured to", clock(row.station.time)]]} />
                <Out url={row.station.url} />
              </>
            )}
          </>
        }
      >
        <p>{report.head}</p>
        {report.facts.length > 0 && <Lines rows={report.facts} />}
        {row.station ? (
          <Lines
            rows={[["At the snow station, 24 hours to " + clock(row.station.time), inches(row.station.snow_in) + " in"]]}
          />
        ) : (
          <Soft>No value from a snow station near this resort.</Soft>
        )}
      </Reason>
      {(snow.length > 0 || limits.length > 0) && call && (
        <Reason
          head="What would change it"
          text={call.runner_up ? "Next if it is closed: " + (names[call.runner_up] ?? call.runner_up) : "The same rule with other numbers"}
        >
          <Changes head={"Less snow at " + resort.name} parts={snow} />
          <Changes head="Another drive limit" parts={limits} />
        </Reason>
      )}
    </section>
  );
}

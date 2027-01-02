import { useMemo, useState } from "react";
import { Compare } from "@/components/compare";
import { Timed } from "@/components/timed";
import { CENTERS, type Call, type Resort, type Row, type Start } from "@/lib/api";
import { duration, inches, known, removedText, spokenDuration } from "@/lib/words";
import { cn } from "@/lib/utils";

const ROW = "grid w-full grid-cols-[minmax(0,1fr)_4rem_4.75rem] items-center gap-2";

/** One row for each resort: the five forecasts as dots on one scale, and the drive.
 * With a start there is also the chart of snow against the drive. */
export function ResortList(props: {
  resorts: Resort[];
  rows: Row[];
  call: Call | null;
  shown: string | null;
  /** The first start: its drives are on the page. */
  start: Start | null;
  /** There is more than one start, so the page says whose drive it is. */
  many: boolean;
  onOpen(id: string): void;
}) {
  const { resorts, rows, call, start } = props;
  const [chart, setChart] = useState(false);
  const compare = chart && call && start;
  const top = useMemo(
    () => Math.max(6, ...rows.flatMap((r) => CENTERS.map((c) => r.votes[c]?.snow_in ?? 0))),
    [rows],
  );
  // The order is that of the server. With no call there is only the snow.
  const order = useMemo(() => {
    const place = new Map<string, number>(call?.ranking.map((r, i) => [r.id, i] as const));
    const snow = (r: Row) => r.median_in ?? -1;
    return [...rows].sort(
      (a, b) =>
        (place.get(a.id) ?? place.size) - (place.get(b.id) ?? place.size) || snow(b) - snow(a),
    );
  }, [rows, call]);
  const minutes = call?.drives[0]?.minutes ?? {};
  return (
    <section aria-labelledby="resorts-head" className="border-t pt-4">
      <div className="flex min-h-11 items-center justify-between gap-3">
        <h2 id="resorts-head" className="text-[21px] leading-tight font-bold tracking-tight">
          All resorts
        </h2>
        {call && start && (
          <div role="group" aria-label="Show as" className="flex rounded-xl bg-muted p-0.5">
            {[false, true].map((it) => (
              <button
                key={String(it)}
                type="button"
                aria-pressed={chart === it}
                onClick={() => setChart(it)}
                className="min-h-11 rounded-[0.65rem] px-3.5 text-sm font-semibold text-muted-foreground outline-none focus-visible:ring-3 focus-visible:ring-ring/50 aria-pressed:bg-background aria-pressed:text-foreground aria-pressed:shadow-sm"
              >
                {it ? "Compare" : "List"}
              </button>
            ))}
          </div>
        )}
      </div>
      <p className="mt-1 text-[15px] leading-snug text-muted-foreground">
        {compare ? (
          <>
            Up is more new snow, left is a shorter drive{props.many && " from " + start.name}. The
            dashed line is the limit of <Timed text={duration(start.limit_min)} />. Tap a dot for its numbers.
          </>
        ) : (
          <>
            Each dot is one forecast of new snow, and the bar is the middle one.{" "}
            {call ? "The best for you comes first." : "The most snow comes first."}
          </>
        )}
      </p>
      {compare && (
        <Compare
          resorts={resorts}
          rows={rows}
          call={call}
          limit={start.limit_min}
          onOpen={props.onOpen}
        />
      )}
      {!compare && (
        <div aria-hidden="true" className={cn(ROW, "mt-3 pb-1 text-right text-[15px] text-muted-foreground")}>
          <span />
          <span>Drive</span>
          <span>New snow</span>
        </div>
      )}
      <ul hidden={!!compare}>
        {order.map((row) => {
          const resort = resorts.find((r) => r.id === row.id);
          if (!resort) return null;
          const drive = minutes[row.id];
          const removed = removedText(call, row.id);
          const pick = call?.pick === row.id;
          const at = (v: number) => (v / top) * 100 + "%";
          const values = CENTERS.map((c) => row.votes[c]?.snow_in).filter(known);
          return (
            <li key={row.id} className="border-t border-foreground/8 first:border-0">
              <button
                type="button"
                aria-current={props.shown === row.id ? "true" : undefined}
                onClick={() => props.onOpen(row.id)}
                className={cn(ROW, "-mx-2 min-h-17 w-[calc(100%+1rem)] rounded-xl px-2 py-2.5 text-left outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 aria-[current]:bg-accent")}
              >
                <span className="min-w-0">
                  <span
                    className={cn(
                      "block text-lg leading-tight font-bold",
                      removed && "text-muted-foreground",
                    )}
                  >
                    {resort.name}
                  </span>
                  {(pick || removed) && (
                    <span className="mt-0.5 block text-[15px] leading-snug text-muted-foreground">
                      {pick && (
                        <span
                          data-pick
                          className="mr-1.5 inline-block rounded-md bg-blue px-1.5 text-sm leading-5 font-bold text-white"
                        >
                          Pick
                        </span>
                      )}
                      {removed}
                    </span>
                  )}
                  <span aria-hidden="true" className="relative mt-1 mr-1.5 block h-6">
                    <i className="absolute inset-x-0 top-1/2 h-px bg-foreground/15" />
                    {values.map((v, i) => (
                      <i
                        key={i}
                        className={cn(
                          "absolute top-1/2 size-2.5 -translate-1/2 rounded-full border border-white",
                          removed ? "bg-[#8fa1b1]" : "bg-blue/65",
                        )}
                        style={{ left: at(v) }}
                      />
                    ))}
                    {known(row.median_in) && (
                      <i
                        className={cn(
                          "absolute top-0.5 h-5 w-[3px] -translate-x-1/2 rounded-full",
                          removed ? "bg-muted-foreground" : "bg-foreground",
                        )}
                        style={{ left: at(row.median_in) }}
                      />
                    )}
                  </span>
                </span>
                <span
                  className={cn(
                    "text-right text-[17px] font-bold tabular-nums",
                    (removed || !known(drive)) && "text-muted-foreground",
                  )}
                >
                  <span aria-hidden="true">{known(drive) ? duration(drive) : "?"}</span>
                  <span className="sr-only">
                    , {known(drive) ? spokenDuration(drive) + " of drive" : "drive not known"}
                  </span>
                </span>
                <span
                  className={cn(
                    "text-right text-[17px] font-bold tabular-nums",
                    (removed || !known(row.median_in)) && "text-muted-foreground",
                  )}
                >
                  {known(row.median_in) ? (
                    <>
                      <span aria-hidden="true">{inches(row.median_in)} in</span>
                      <span className="sr-only">
                        , {inches(row.median_in)} inches of new snow, {values.length} of 5 forecasts
                      </span>
                    </>
                  ) : (
                    <>
                      <span aria-hidden="true">?</span>
                      <span className="sr-only">, new snow not known</span>
                    </>
                  )}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

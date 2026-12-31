import { useMemo } from "react";
import { CENTERS, type Call, type Resort, type Row } from "@/lib/api";
import { duration, inches, known, removedText, spokenDuration } from "@/lib/words";
import { cn } from "@/lib/utils";

/** One row for each resort: the five forecasts as dots on one scale, and the drive. */
export function ResortList(props: {
  resorts: Resort[];
  rows: Row[];
  call: Call | null;
  shown: string | null;
  onOpen(id: string): void;
}) {
  const { resorts, rows, call } = props;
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
      <h2 id="resorts-head" className="text-base font-bold">
        All resorts
      </h2>
      <p className="text-[13px] text-muted-foreground">
        Each dot is one forecast of new snow, and the bar is the middle one.{" "}
        {call ? "The best for you comes first." : "The most snow comes first."}
      </p>
      <ul className="mt-2">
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
                className="-mx-2 grid min-h-14 w-[calc(100%+1rem)] grid-cols-[8.6rem_minmax(0,1fr)_3.4rem] items-center gap-3 rounded-xl px-2 py-2 text-left outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 aria-[current]:bg-accent"
              >
                <span className="min-w-0">
                  <span
                    className={cn(
                      "block text-sm leading-tight font-semibold",
                      removed && "text-muted-foreground",
                    )}
                  >
                    {resort.name}
                  </span>
                  <span className="mt-0.5 block text-xs leading-tight text-muted-foreground">
                    {pick && (
                      <span
                        data-pick
                        className="mr-1.5 inline-block rounded-md bg-blue px-1.5 text-[11px] leading-4.5 font-bold text-white"
                      >
                        Pick
                      </span>
                    )}
                    {known(drive) ? (
                      <>
                        <span aria-hidden="true">{duration(drive)}</span>
                        <span className="sr-only">, {spokenDuration(drive)} of drive</span>
                        {removed && ", " + removed}
                      </>
                    ) : (
                      (removed ?? resort.state)
                    )}
                  </span>
                </span>
                <span aria-hidden="true" className="relative mr-1.5 block h-6">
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
                <span
                  className={cn(
                    "text-right text-sm font-bold tabular-nums",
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

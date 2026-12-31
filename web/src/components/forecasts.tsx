import { CENTERS, type Center, type Row } from "@/lib/api";
import { CENTER_NAMES, inches, known } from "@/lib/words";
import { cn } from "@/lib/utils";

/** The five forecasts side by side. Blue backs the pick. */
export function Forecasts({ row, backers }: { row: Row; backers: Center[] | null }) {
  const values = CENTERS.map((c) => row.votes[c]?.snow_in ?? null);
  const top = Math.max(4, ...values.filter(known));
  return (
    <figure>
      <figcaption className="flex items-baseline justify-between gap-3 text-sm">
        <span className="font-bold">Five forecasts of new snow</span>
        {backers !== null && (
          <span className="flex items-center gap-1.5 text-[13px] text-muted-foreground">
            <i className="size-2.5 rounded-[3px] bg-blue" />
            backs the pick
          </span>
        )}
      </figcaption>
      <ul className="mt-3 grid grid-cols-5 gap-2">
        {CENTERS.map((center, i) => {
          const value = values[i];
          const backs = backers?.includes(center) ?? false;
          return (
            <li key={center} className="grid gap-1 text-center">
              <span className="sr-only">
                {CENTER_NAMES[center].long}:{" "}
                {known(value) ? inches(value) + " inches" : "no value"}
                {backs && ", backs the pick"}
              </span>
              <div aria-hidden="true" className="flex h-25 flex-col justify-end gap-1">
                <span
                  className={cn(
                    "text-[13px]",
                    backs ? "font-bold text-foreground" : "text-muted-foreground",
                  )}
                >
                  {inches(value) ?? "none"}
                </span>
                {known(value) ? (
                  <span
                    className={cn(
                      "block w-full rounded-t-lg rounded-b-sm transition-[height] duration-300",
                      backs ? "bg-blue" : "bg-[#c5d2dd]",
                    )}
                    style={{ height: Math.max(3, (value / top) * 76) + "px" }}
                  />
                ) : (
                  <span className="no-value block h-8 w-full rounded-lg border border-dashed border-input" />
                )}
              </div>
              <span aria-hidden="true" className="text-xs text-muted-foreground">
                {CENTER_NAMES[center].short}
              </span>
            </li>
          );
        })}
      </ul>
    </figure>
  );
}

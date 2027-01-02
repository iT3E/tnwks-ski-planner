import { ChevronDown } from "lucide-react";
import { Soft } from "@/components/detail";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import {
  type DayWeather,
  type FlowPlace,
  forecastsOf,
  gustText,
  type PastDay,
  pastText,
  snowText,
  spread,
  weatherOn,
} from "@/lib/flow";
import { cn } from "@/lib/utils";
import { dayNumber, longDay, weekday } from "@/lib/words";

const shortDate = (date: string) =>
  new Intl.DateTimeFormat("en-US", { timeZone: "UTC", month: "short", day: "numeric" }).format(
    new Date(date + "T12:00:00Z"),
  );
const whole = (v: number | null | undefined) => (typeof v === "number" ? String(Math.round(v)) : "not known");

/** Each bar goes from the lowest to the highest forecast, and the mark is the middle one. */
function NextDays({ place, date }: { place: FlowPlace; date: string }) {
  const rows = place.five_days.map((d) => {
    const all = forecastsOf(d);
    return {
      date: d.date,
      snow: spread(all.map((f) => f.snow_in)),
      cold: spread(all.map((f) => f.low_f))?.mid,
      warm: spread(all.map((f) => f.high_f))?.mid,
      gust: spread(all.map((f) => f.gust_mph))?.high,
      count: all.length,
    };
  });
  const most = Math.max(1, ...rows.map((r) => r.snow?.high ?? 0));
  const share = (v: number) => (v / most) * 100 + "%";
  return (
    <ol className="mt-2">
      {rows.map(({ date: on, snow, cold, warm, gust, count }) => (
        <li
          key={on}
          data-weather-day={on}
          className={cn("-mx-2 rounded-xl px-2 py-2.5", on === date && "bg-accent")}
        >
          <div className="flex items-center gap-3">
            <span className="w-14 shrink-0 text-[15px] font-bold">
              {weekday(on)} {dayNumber(on)}
            </span>
            {snow ? (
              <span aria-hidden="true" className="relative h-3 flex-1 rounded-full bg-border/70">
                <span
                  className="absolute inset-y-0 rounded-full bg-[#8fbbe6]"
                  style={{ left: share(snow.low), width: share(Math.max(snow.high - snow.low, most * 0.02)) }}
                />
                <span
                  className="absolute -inset-y-0.5 w-1 -translate-x-1/2 rounded-full bg-foreground"
                  style={{ left: share(snow.mid) }}
                />
              </span>
            ) : (
              <span aria-hidden="true" className="no-value h-3 flex-1 rounded-full" />
            )}
            <span className="w-[4.5rem] shrink-0 text-right text-[15px] font-bold">{snowText(snow?.mid)}</span>
          </div>
          <p className="mt-1 pl-[4.25rem] text-[15px] leading-snug text-muted-foreground">
            {snow && snow.low.toFixed(1) + " to " + snow.high.toFixed(1) + " in, "}
            {whole(cold)} to {whole(warm)} F, <span className="whitespace-nowrap">gusts to {gustText(gust)}</span>
            {count < 5 && ". " + count + " of 5 forecasts"}
          </p>
        </li>
      ))}
    </ol>
  );
}

function EachForecast({ day, names }: { day: DayWeather; names: Record<string, string> }) {
  const cell = "py-2 text-right font-semibold";
  return (
    <Collapsible className="mt-1">
      <CollapsibleTrigger className="group/each flex min-h-11 items-center gap-2 rounded-lg text-sm font-semibold text-blue outline-none focus-visible:ring-3 focus-visible:ring-ring/50">
        Each forecast for {weekday(day.date)}
        <ChevronDown aria-hidden="true" className="size-4 transition-transform group-data-[state=open]/each:rotate-180" />
      </CollapsibleTrigger>
      <CollapsibleContent>
        <table className="w-full text-[15px]">
          <thead className="text-[15px] text-muted-foreground">
            <tr>
              <th className="py-1 text-left font-medium">Forecast</th>
              <th className="py-1 text-right font-medium">Snow</th>
              <th className="py-1 text-right font-medium">Low, high</th>
              <th className="py-1 text-right font-medium">Gust</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(day.forecasts).map(([id, f]) => (
              <tr key={id} className="border-t">
                <th className="py-2 text-left font-medium">{names[id] ?? id}</th>
                {f ? (
                  <>
                    <td className={cell}>{snowText(f.snow_in)}</td>
                    <td className={cell}>
                      {whole(f.low_f)}, {whole(f.high_f)} F
                    </td>
                    <td className={cell}>{gustText(f.gust_mph)}</td>
                  </>
                ) : (
                  <td colSpan={3} className="py-2 text-right text-muted-foreground">
                    not known for this day
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </CollapsibleContent>
    </Collapsible>
  );
}

function Past({ days }: { days: PastDay[] }) {
  const { head, lines, top } = pastText(days, shortDate);
  const marks = [0, 7, 14, days.length - 1].filter((n, i, all) => days[n] && all.indexOf(n) === i);
  return (
    <>
      <div
        role="img"
        aria-label={"New snow of each day. " + head + ". " + lines.join(" ")}
        className="mt-3 flex h-28 items-end gap-[3px] border-b border-input"
      >
        {days.map((d) => (
          <span
            key={d.date}
            data-past={d.snow_in === null ? "not-known" : d.snow_in}
            className={cn(
              "flex-1 rounded-t-[3px]",
              d.snow_in === null ? "no-value h-full" : d.snow_in === top && top > 0 ? "bg-blue" : "bg-[#8fbbe6]",
            )}
            style={d.snow_in === null ? undefined : { height: Math.max(2, (d.snow_in / Math.max(top, 1)) * 100) + "%" }}
          />
        ))}
      </div>
      <div aria-hidden="true" className="mt-1 flex justify-between text-xs text-muted-foreground">
        {marks.map((n) => (
          <span key={n}>{shortDate(days[n]?.date ?? "")}</span>
        ))}
      </div>
      <ul className="mt-2 grid gap-0.5 text-base leading-snug">
        {lines.map((l) => (
          <li key={l}>{l}</li>
        ))}
      </ul>
      <Soft>From one weather model, and no measurement on the ground. A striped bar is a day we do not know.</Soft>
    </>
  );
}

/** The middle forecast of new snow for each day. Null is not known. */
const middles = (place: FlowPlace) =>
  place.five_days.map((d) => ({ date: d.date, snow: spread(forecastsOf(d).map((f) => f.snow_in))?.mid ?? null }));

/** The answer in one line. A day that we do not know is never counted as dry. */
export function forecastLine(place: FlowPlace): string {
  const days = middles(place);
  const known = days.flatMap((d) => (d.snow === null ? [] : [{ date: d.date, snow: d.snow }]));
  const best = known.reduce<(typeof known)[number] | null>((a, d) => (a && a.snow >= d.snow ? a : d), null);
  const end = days[days.length - 1];
  if (!best || !end) return "New snow not known";
  if (known.length < days.length) return "New snow not known for each day";
  const sum = known.reduce((n, d) => n + d.snow, 0);
  const until = "new snow through " + weekday(end.date);
  return sum < 0.5 ? "Hardly any " + until : sum.toFixed(1) + " in of " + until + ", most on " + weekday(best.date);
}

/** One column for each day, in sight without a tap. */
export function DayBars({ place, date }: { place: FlowPlace; date: string }) {
  const days = middles(place);
  const top = Math.max(2, ...days.map((d) => d.snow ?? 0));
  return (
    <ol aria-label="New snow of each day" data-day-bars className="mt-3 flex gap-2">
      {days.map((d) => (
        <li
          key={d.date}
          className={cn("flex min-w-0 flex-1 flex-col-reverse items-center gap-1 rounded-xl py-2", d.date === date && "bg-accent")}
        >
          <span className="text-[15px]">{weekday(d.date)}</span>
          <span aria-hidden="true" className="flex h-21 w-full items-end px-2">
            <span
              className={cn("w-full rounded-t-[4px]", d.snow === null ? "no-value h-full" : d.date === date ? "bg-blue" : "bg-[#8fbbe6]")}
              style={d.snow === null ? undefined : { height: Math.max(4, (d.snow / top) * 100) + "%" }}
            />
          </span>
          <b className="text-center text-[15px] leading-tight">{snowText(d.snow)}</b>
        </li>
      ))}
    </ol>
  );
}

export function ForecastPart(props: { place: FlowPlace; date: string; names: Record<string, string> }) {
  const { place, date } = props;
  const day = weatherOn(place, date);
  const fresh = day?.fresh_snow_in;
  return (
    <>
      <NextDays place={place} date={date} />
      {day && <EachForecast day={day} names={props.names} />}
      <p className="mt-1 text-base leading-snug">
        Three days up to {longDay(date)}:{" "}
        <strong>
          {fresh ? snowText(fresh.median) + ", from " + fresh.low.toFixed(1) + " to " + snowText(fresh.high) : "not known"}
        </strong>
        .
      </p>
      <Soft>
        New snow of each day. The bar goes from the lowest to the highest forecast, and the dark mark is the
        middle.
      </Soft>
    </>
  );
}

export const pastLine = (place: FlowPlace) =>
  place.past?.days.length ? pastText(place.past.days, shortDate).head : "Not known yet";

export const PastPart = ({ place }: { place: FlowPlace }) =>
  place.past?.days.length ? <Past days={place.past.days} /> : <p>Not known yet.</p>;

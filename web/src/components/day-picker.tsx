import { DAY, DAYS } from "@/components/sides";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import type { Results } from "@/lib/api";
import { dayNumber, inches, longDay, most, weekday } from "@/lib/words";

export function DayPicker(props: {
  days: Results["days"];
  day: string | null;
  onDay(day: string): void;
}) {
  const snow = props.days.map((d) => most(d.resorts));
  const top = Math.max(4, ...snow.map((v) => v ?? 0));
  return (
    <ToggleGroup
      type="single"
      value={props.day ?? ""}
      onValueChange={(v) => v && props.onDay(v)}
      aria-label="Ski day"
      className={DAYS}
    >
      {props.days.map((d, i) => (
        <ToggleGroupItem
          key={d.date}
          value={d.date}
          aria-label={
            longDay(d.date) +
            (snow[i] === null ? "" : ", up to " + inches(snow[i]) + " inches of new snow")
          }
          className={DAY + " group/day h-15 flex-col gap-0"}
        >
          <span className="text-sm leading-4">{weekday(d.date)}</span>
          <span className="leading-5">{dayNumber(d.date)}</span>
          <span className="flex h-3 w-4 items-end border-b border-white/50 group-data-[state=on]/day:border-foreground/30">
            <span
              className="block w-full rounded-t-[2px] bg-white transition-[height] group-data-[state=on]/day:bg-blue"
              style={{ height: Math.round(((snow[i] ?? 0) / top) * 100) + "%" }}
            />
          </span>
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  );
}

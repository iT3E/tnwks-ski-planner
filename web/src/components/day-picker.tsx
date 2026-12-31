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
      className="glass absolute inset-x-3 top-[max(0.75rem,env(safe-area-inset-top))] z-10 w-auto rounded-[1.25rem] p-1 lg:right-auto lg:left-5 lg:top-5 lg:w-[27rem]"
    >
      {props.days.map((d, i) => (
        <ToggleGroupItem
          key={d.date}
          value={d.date}
          aria-label={
            longDay(d.date) +
            (snow[i] === null ? "" : ", up to " + inches(snow[i]) + " inches of new snow")
          }
          className="group/day grid h-15 min-w-0 flex-1 justify-items-center gap-0 rounded-2xl! px-0 pt-1.5 pb-1 text-xs font-medium text-foreground hover:bg-white/80 hover:text-foreground data-[state=on]:bg-primary data-[state=on]:text-primary-foreground"
        >
          <span>{weekday(d.date)}</span>
          <span className="text-[17px] leading-5 font-bold">{dayNumber(d.date)}</span>
          <span className="flex h-2 w-7 items-end overflow-hidden rounded-xs bg-foreground/10 group-data-[state=on]/day:bg-white/25">
            <span
              className="block w-full bg-blue transition-[height] group-data-[state=on]/day:bg-[#9dbcff]"
              style={{ height: Math.round(((snow[i] ?? 0) / top) * 100) + "%" }}
            />
          </span>
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  );
}

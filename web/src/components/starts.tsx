import { ChevronDown, MapPin, X } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { Timed } from "@/components/timed";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Slider } from "@/components/ui/slider";
import type { Start } from "@/lib/api";
import { LIMIT, MAX_STARTS, startFrom } from "@/lib/starts";
import { TOWNS } from "@/lib/towns";
import { duration, spokenDuration } from "@/lib/words";

function LimitSlider(props: { start: Start; label: string; onLimit(limit: number): void }) {
  const [value, setValue] = useState(props.start.limit_min);
  useEffect(() => setValue(props.start.limit_min), [props.start.limit_min]);
  return (
    <div>
      <div className="flex items-baseline justify-between text-sm">
        <span className="font-bold">{props.label}</span>
        <span className="text-base font-bold"><Timed text={duration(value)} /></span>
      </div>
      {/* The whole row takes the finger, 44 px high. */}
      <Slider
        value={[value]}
        min={LIMIT.min}
        max={Math.max(LIMIT.max, props.start.limit_min)}
        step={LIMIT.step}
        onValueChange={([v]) => setValue(v)}
        onValueCommit={([v]) => props.onLimit(v)}
        thumbLabel={props.label}
        thumbText={spokenDuration(value)}
        className="h-11 cursor-pointer"
      />
    </div>
  );
}

function TownSelect(props: { label: string; value?: string; onTown(start: Start): void; limit: number }) {
  const id = useId();
  const own = props.value !== undefined && !TOWNS.some((t) => t.name === props.value);
  return (
    <div className="relative">
      <label htmlFor={id} className="sr-only">
        {props.label}
      </label>
      <MapPin aria-hidden="true" className="pointer-events-none absolute top-3.5 left-3.5 size-4.5 text-blue" />
      <select
        id={id}
        value={props.value ?? ""}
        onChange={(e) => {
          const town = TOWNS.find((t) => t.name === e.target.value);
          if (town) props.onTown(startFrom(town, props.limit));
        }}
        className="h-12 w-full cursor-pointer appearance-none rounded-xl border border-input bg-background pr-10 pl-10.5 text-base font-semibold outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/40"
      >
        {props.value === undefined && (
          <option value="" disabled>
            {props.label}
          </option>
        )}
        {own && <option value={props.value}>{props.value}</option>}
        {TOWNS.map((t) => (
          <option key={t.name}>{t.name}</option>
        ))}
      </select>
      <ChevronDown aria-hidden="true" className="pointer-events-none absolute top-4 right-3.5 size-4 text-muted-foreground" />
    </div>
  );
}

/** The drive limit, and where each person starts. It stays in this browser. */
export function Starts({ starts, onStarts }: { starts: Start[]; onStarts(starts: Start[]): void }) {
  const change = (at: number, next: Start | null) =>
    onStarts(starts.flatMap((s, i) => (i !== at ? [s] : next ? [next] : [])));
  if (!starts.length)
    return (
      <div className="grid gap-3">
        <TownSelect
          label="Choose a town near you"
          limit={LIMIT.first}
          onTown={(s) => onStarts([s])}
        />
        <p className="text-[13px] text-muted-foreground">
          It stays in this browser. Our server uses it for one answer and does not keep it.
        </p>
      </div>
    );
  const [first] = starts;
  return (
    <div className="grid gap-1">
      <LimitSlider
        start={first}
        label="My drive limit"
        onLimit={(limit_min) => change(0, { ...first, limit_min })}
      />
      <Collapsible>
        <CollapsibleTrigger className="group/more -mx-2 flex min-h-11 items-center gap-2 rounded-lg px-2 text-sm font-semibold outline-none focus-visible:ring-3 focus-visible:ring-ring/50">
          <MapPin className="size-4 text-blue" />
          From {first.name}
          {starts.length > 1 && " and " + (starts.length - 1) + " more"}
          <ChevronDown className="size-4 text-muted-foreground transition-transform group-data-[state=open]/more:rotate-180" />
        </CollapsibleTrigger>
        <CollapsibleContent className="grid gap-4 pt-1 pb-2">
          <TownSelect
            label="My start"
            value={first.name}
            limit={first.limit_min}
            onTown={(s) => change(0, s)}
          />
          {starts.slice(1).map((s, i) => (
            <div key={s.name + s.lat + s.lon + i} className="rounded-xl border p-3">
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold">{s.name}</span>
                <Button
                  variant="ghost"
                  className="size-11"
                  aria-label={"Remove " + s.name}
                  onClick={() => change(i + 1, null)}
                >
                  <X />
                </Button>
              </div>
              <LimitSlider
                start={s}
                label={"Limit from " + s.name}
                onLimit={(limit_min) => change(i + 1, { ...s, limit_min })}
              />
            </div>
          ))}
          {starts.length < MAX_STARTS && (
            <TownSelect
              key={starts.length}
              label="Add someone from another town"
              limit={first.limit_min}
              onTown={(s) => onStarts([...starts, s])}
            />
          )}
          <p className="text-[13px] text-muted-foreground">
            Starts stay in this browser. Our server uses them for one answer and does not keep them.
          </p>
        </CollapsibleContent>
      </Collapsible>
    </div>
  );
}

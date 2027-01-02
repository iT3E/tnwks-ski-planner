import { Fragment } from "react";
import { Inline } from "@/components/sides";
import type { Start } from "@/lib/api";
import { LIMIT, startFrom } from "@/lib/starts";
import { TOWNS } from "@/lib/towns";
import { cn } from "@/lib/utils";
import { spokenDuration } from "@/lib/words";

/** Whole hours, and the limit that a person set with the slider. */
function limits(now: number): [string, string][] {
  const all = new Set([now]);
  for (let min = LIMIT.min; min <= LIMIT.max; min += 60) all.add(min);
  return [...all].sort((a, b) => a - b).map((min) => [String(min), spokenDuration(min)]);
}

/** A start that is no town of our list keeps its own name. */
function towns(now: string): [string, string][] {
  const names = TOWNS.map((t) => t.name);
  return (names.includes(now) ? names : [now, ...names]).map((name) => [name, name]);
}

/** What the page looks for, as one sentence. With more starts each has its own pair. */
export function ResortAsk(props: { starts: Start[]; onStarts(starts: Start[]): void; isShort?: boolean }) {
  const { starts, onStarts, isShort } = props;
  const change = (at: number, next: Start) => onStarts(starts.map((s, i) => (i === at ? next : s)));
  return (
    <p
      data-ask
      className={cn(
        "leading-[1.42] font-medium text-balance text-[#dbe6ff]",
        isShort ? "mt-1.5 text-xl" : "mt-3.5 text-[25px]",
      )}
    >
      {isShort ? "" : "The most new snow"}
      {!starts.length && " near you"}
      {starts.map((s, i) => {
        const whose = i ? ", start " + (i + 1) : "";
        return (
          <Fragment key={i}>
            {i ? " and within " : isShort ? "Within " : " within "}
            <Inline
              label={"Longest drive" + whose}
              value={String(s.limit_min)}
              options={limits(s.limit_min)}
              onValue={(v) => change(i, { ...s, limit_min: Number(v) })}
            />{" "}
            of{" "}
            <Inline
              label={"Driving from" + whose}
              value={s.name}
              options={towns(s.name)}
              onValue={(name) => {
                const town = TOWNS.find((t) => t.name === name);
                if (town) change(i, startFrom(town, s.limit_min));
              }}
            />
          </Fragment>
        );
      })}
    </p>
  );
}

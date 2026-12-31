import { CableCar, ChevronDown } from "lucide-react";
import { useMemo } from "react";
import { LEVEL_NAMES, LevelMark } from "@/components/level-mark";
import { wordsOf } from "@/components/mountain-view";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { LEVELS, type Mountain } from "@/scene/pack";
import type { Choice } from "@/scene/scene";
import { cn } from "@/lib/utils";
import { unnamedRuns } from "@/lib/words";

/** All that the map shows, as text: for a screen reader, and to find a name. */
export function RunList(props: {
  land: Mountain;
  choice: Choice | null;
  onChoose(choice: Choice): void;
}) {
  const { land } = props;
  const groups = useMemo(() => {
    const row = (choice: Choice) => {
      const [name, text] = wordsOf(land, choice);
      return { choice, name, text };
    };
    const byName = (a: { name: string }, b: { name: string }) =>
      a.name.localeCompare(b.name, "en", { numeric: true });
    return [
      {
        head: "Lifts",
        mark: <CableCar aria-hidden="true" className="size-4 text-lift" />,
        count: land.about.lifts.length,
        unnamed: null,
        rows: land.about.lifts.map((_, index) => row({ kind: "lift", index })).sort(byName),
      },
      ...LEVELS.map((level) => ({
        head: LEVEL_NAMES[level] + " runs",
        mark: <LevelMark level={level} />,
        count: land.about.runs.filter((r) => r.level === level).length,
        unnamed: unnamedRuns(land.about.runs.filter((r) => r.level === level && !r.name)),
        rows: land.about.runs
          .flatMap((r, index) => (r.level === level && r.name ? [row({ kind: "run", index })] : []))
          .sort(byName),
      })),
    ].filter((g) => g.count);
  }, [land]);

  return (
    <Collapsible className="border-t pt-1">
      <CollapsibleTrigger className="group/list flex min-h-12 w-full items-center justify-between gap-2 rounded-lg text-left text-sm font-bold outline-none focus-visible:ring-3 focus-visible:ring-ring/50">
        {land.about.runs.length} runs and {land.about.lifts.length} lifts
        <ChevronDown className="size-4 text-muted-foreground transition-transform group-data-[state=open]/list:rotate-180" />
      </CollapsibleTrigger>
      <CollapsibleContent className="grid gap-4 pb-3">
        {groups.map((g) => (
          <section key={g.head}>
            <h3 className="flex items-center gap-2 py-1 text-sm font-bold">
              {g.mark}
              {g.head}
              <span className="font-normal text-muted-foreground">{g.count}</span>
            </h3>
            <ul>
              {g.rows.map((r) => {
                const on =
                  props.choice?.kind === r.choice.kind && props.choice.index === r.choice.index;
                return (
                  <li key={r.choice.index}>
                    <button
                      type="button"
                      aria-pressed={on}
                      onClick={() => props.onChoose(r.choice)}
                      className={cn(
                        "-mx-2 flex min-h-11 w-[calc(100%+1rem)] items-center justify-between gap-3 rounded-lg px-2 text-left text-sm outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50",
                        on && "bg-accent",
                      )}
                    >
                      <span className="font-medium">{r.name}</span>
                      <span className="text-right text-[13px] text-muted-foreground">
                        {r.text.slice(r.text.indexOf(", ") + 2)}
                      </span>
                    </button>
                  </li>
                );
              })}
              {g.unnamed && (
                <li className="flex min-h-11 items-center text-sm text-muted-foreground">
                  {g.unnamed}
                </li>
              )}
            </ul>
          </section>
        ))}
      </CollapsibleContent>
    </Collapsible>
  );
}

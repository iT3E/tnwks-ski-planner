import { CableCar, ChevronDown, ChevronRight, MountainSnow } from "lucide-react";
import { type ReactNode, type Ref, useId } from "react";
import { cn } from "@/lib/utils";
import { longDay } from "@/lib/words";

export type Side = "resorts" | "backcountry";
const SIDES = [
  ["resorts", "Resorts", CableCar],
  ["backcountry", "Backcountry", MountainSnow],
] as const;

/** The two sides of the app. It stands on top of each screen, and the sides share nothing else. */
function Switch({ side, onSide }: { side: Side | null; onSide(side: Side): void }) {
  return (
    <nav aria-label="Resorts or backcountry" className="grid grid-cols-[1fr_1.3fr] gap-1 rounded-2xl bg-white/12 p-1">
      {SIDES.map(([id, name, Icon]) => (
        <button
          key={id}
          type="button"
          aria-current={id === side ? "page" : undefined}
          onClick={() => onSide(id)}
          className={cn(
            "flex min-h-12.5 items-center justify-center gap-2 rounded-xl text-[17px] font-semibold outline-none focus-visible:ring-3 focus-visible:ring-focus",
            id === side ? "bg-white font-bold text-band" : "text-white hover:bg-band",
          )}
        >
          <Icon aria-hidden="true" className="size-5.5 shrink-0" />
          {name}
        </button>
      ))}
    </nav>
  );
}

/** The color band with the switch. Each side has its own color, so that nobody mixes them up. The
 * screen that compares them is no side (null), so it has both colors and no side is lit. */
export function Band(props: { side: Side | null; onSide(side: Side): void; children?: ReactNode }) {
  return (
    <header
      data-side={props.side ?? "none"}
      className={cn(
        props.side ? "bg-band" : "bg-blue",
        "px-3 pt-[max(0.75rem,env(safe-area-inset-top))] pb-4.5 text-white lg:px-7",
        props.side === "resorts" ? "[--band:var(--blue)]" : "[--band:var(--ink)]",
      )}
      style={props.side ? undefined : { backgroundImage: "linear-gradient(90deg, var(--blue), var(--ink))" }}
    >
      <div className="lg:max-w-105">
        <Switch side={props.side} onSide={props.onSide} />
      </div>
      <div className="px-1.5 lg:px-0">{props.children}</div>
    </header>
  );
}

/** The way to the screen that compares the sides for a day. It stands in the band of both. */
export function CantDecide({ day, onOpen }: { day: string | null; onOpen(): void }) {
  return (
    <button
      type="button"
      data-cant-decide
      onClick={onOpen}
      className="mt-3 flex min-h-13.5 w-full items-center justify-between gap-3 rounded-[0.875rem] bg-[#f5b83d] px-4 py-2 text-left text-base leading-tight text-[#0c2231] outline-none hover:bg-[#ffc95a] focus-visible:ring-3 focus-visible:ring-white lg:max-w-105"
    >
      <span>
        <b className="font-bold">Can’t decide?</b> Resort or backcountry
        {day && " on " + longDay(day).split(",")[0]}
      </span>
      <ChevronRight aria-hidden="true" className="size-5 shrink-0" />
    </button>
  );
}

/** A choice inside a sentence. It is a plain select, so that each phone shows its own list. */
export function Inline(props: {
  label: string;
  value: string;
  options: [value: string, text: string][];
  onValue(value: string): void;
  isOnWhite?: boolean;
}) {
  const id = useId();
  const text = props.options.find(([value]) => value === props.value)?.[1] ?? props.options[0]?.[1];
  return (
    <span
      className={cn(
        "relative inline-flex min-h-11 items-center rounded-lg focus-within:ring-3",
        props.isOnWhite ? "focus-within:ring-ring" : "focus-within:ring-focus",
      )}
    >
      <label htmlFor={id} className="sr-only">
        {props.label}
      </label>
      <span
        aria-hidden="true"
        className={cn(
          "flex items-center gap-1 border-b-2 leading-tight font-bold whitespace-nowrap",
          props.isOnWhite ? "border-blue text-blue" : "border-white/55 text-white",
        )}
      >
        {text}
        <ChevronDown className="size-4 shrink-0" />
      </span>
      <select
        id={id}
        value={props.value}
        onChange={(e) => props.onValue(e.target.value)}
        className="absolute inset-0 size-full cursor-pointer appearance-none text-base opacity-0"
      >
        {props.options.map(([value, name]) => (
          <option key={value} value={value} className="text-foreground">
            {name}
          </option>
        ))}
      </select>
    </span>
  );
}

/** The days in the band. Both sides use the same buttons. */
export const DAYS = "mt-4.5 flex w-full gap-1.5 lg:max-w-105";
export const DAY =
  "h-11.5 min-w-0 flex-1 rounded-xl! bg-white/10 px-0 text-base font-semibold text-white hover:bg-white/14 hover:text-white focus-visible:ring-3 focus-visible:ring-focus data-[state=on]:bg-white data-[state=on]:font-bold data-[state=on]:text-band";

/** The screen below the band. On a desk the picture stays and the text scrolls. */
export const SCREEN = "lg:flex lg:h-dvh lg:flex-col";
export const BODY =
  "lg:grid lg:min-h-0 lg:flex-1 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,.85fr)] lg:grid-rows-[minmax(0,1fr)]";
const COLUMN = "bg-background px-5 pt-5 lg:h-full lg:overflow-y-auto lg:border-l lg:px-7 lg:pt-6";

/** The text beside or below the picture. Its parts are direct children: hold.ts looks for them there. The room at its end is for the label of the sample. */
export function Column(props: { of: Ref<HTMLElement>; className?: string; children: ReactNode }) {
  return (
    <main ref={props.of} data-column className={cn(COLUMN, "pb-20", props.className)}>
      {props.children}
    </main>
  );
}

/** One question with its answer in a line, and the details on a tap. "always" stays in sight. */
export function Section(props: {
  id: string;
  name: string;
  answer: string;
  isOpen: boolean;
  onOpen(isOpen: boolean): void;
  always?: ReactNode;
  children: ReactNode;
}) {
  const id = "section-" + props.id;
  return (
    <section data-section={props.id} className="border-t py-4">
      <h2>
        <button
          type="button"
          id={id + "-name"}
          aria-expanded={props.isOpen}
          aria-controls={id}
          onClick={() => props.onOpen(!props.isOpen)}
          className="flex min-h-11 w-full items-center gap-3 rounded-lg text-left outline-none focus-visible:ring-3 focus-visible:ring-ring"
        >
          <span className="flex-1">
            <span className="block text-[21px] leading-tight font-bold tracking-tight">{props.name}</span>
            <span className="mt-0.5 block text-base leading-snug font-normal text-muted-foreground">{props.answer}</span>
          </span>
          <ChevronDown
            aria-hidden="true"
            className={cn("size-5 shrink-0 text-muted-foreground transition-transform", props.isOpen && "rotate-180")}
          />
        </button>
      </h2>
      {props.always}
      <div id={id} role="region" aria-labelledby={id + "-name"} hidden={!props.isOpen} className="pt-3.5">
        {props.isOpen && props.children}
      </div>
    </section>
  );
}

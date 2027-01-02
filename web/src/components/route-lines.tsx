import { ChevronDown } from "lucide-react";
import { useId, useState } from "react";
import { Out } from "@/components/detail";
import { cn } from "@/lib/utils";
import { link } from "@/lib/why";
import { type GroundSource, isSketch, type Route } from "@/scene/pack";

/** What stands under the 3D view: the sources of the ground, and what we do not know of the lines.
 * How to read the lines is one tap away. */
export function GroundNote({ routes, sources }: { routes: Route[]; sources: GroundSource[] }) {
  const id = useId();
  const [isOpen, setOpen] = useState(false);
  return (
    <div data-ground-note className="px-5 pt-3 text-sm leading-snug text-muted-foreground lg:px-7">
      <ul aria-label="Sources of the ground">
        {sources.map((s, i) => (
          <li key={i + s.title}>Ground: {link(s.url) ? <Out url={s.url}>{s.title}</Out> : s.title}</li>
        ))}
      </ul>
      {routes.some((r) => !r.down?.length) && (
        <p className="mt-1">A route with no dashed line: we do not know its way down.</p>
      )}
      <button
        type="button"
        aria-expanded={isOpen}
        aria-controls={id}
        onClick={() => setOpen(!isOpen)}
        className="flex min-h-11 items-center gap-1.5 rounded-lg text-[15px] font-semibold text-blue outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring"
      >
        How to read this view
        <ChevronDown aria-hidden="true" className={cn("size-4 transition-transform", isOpen && "rotate-180")} />
      </button>
      <p id={id} hidden={!isOpen} className="pb-3">
        Solid line: way up. Dashed line: way down.
        {routes.some(isSketch) && " White line with a colored edge: our sketch, not a recorded track."} Heights
        are drawn 1.4 times as tall.
      </p>
    </div>
  );
}

/** The line of a route as the map draws it. */
export function LineSample({ color, isSketch }: { color: string; isSketch: boolean }) {
  return (
    <svg aria-hidden="true" data-line viewBox="0 0 28 10" className="h-2.5 w-7 shrink-0 overflow-visible">
      <path d="M2 5H26" stroke={isSketch ? color : "#ffffff"} strokeWidth="8" strokeLinecap="round" />
      <path d="M2 5H26" stroke={isSketch ? "#ffffff" : color} strokeWidth="4.5" strokeLinecap="round" />
    </svg>
  );
}

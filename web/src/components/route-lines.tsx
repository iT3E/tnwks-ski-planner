import { Out } from "@/components/detail";
import { link } from "@/lib/why";
import { type GroundSource, isSketch, type Route } from "@/scene/pack";

/** What stands under the 3D view: what the lines mean, and the sources of the ground. */
export function GroundNote({ routes, sources }: { routes: Route[]; sources: GroundSource[] }) {
  const hasNoDown = routes.some((r) => !r.down?.length);
  return (
    <div data-ground-note className="px-5 py-3 text-sm leading-snug text-muted-foreground lg:px-7">
      <ul aria-label="Sources of the ground">
        {sources.map((s, i) => (
          <li key={i + s.title}>Ground: {link(s.url) ? <Out url={s.url}>{s.title}</Out> : s.title}</li>
        ))}
      </ul>
      <p className="mt-1">
        Solid line: way up. Dashed line: way down.
        {hasNoDown && " With no dashed line we do not know the way down."}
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

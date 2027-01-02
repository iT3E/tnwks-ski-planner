import { Out } from "@/components/detail";
import { cn } from "@/lib/utils";
import { link } from "@/lib/why";
import { type GroundSource, isSketch, ROUTE_COLORS, type Route } from "@/scene/pack";

interface Props {
  routes: Route[];
  /** They stand under the list, with a link when there is one. */
  sources: GroundSource[];
  chosen: string | null;
  onChoose(route: string | null): void;
}

/** What stands under the 3D view: its routes as a list, and the sources of its ground. A tap lights up the line, and a tap on a line its row. */
export function RouteLines({ routes, sources, chosen, onChoose }: Props) {
  const hasNoDown = routes.some((r) => !r.down?.length);
  return (
    <div className="mt-3">
      <div role="group" aria-label="Routes on the map" className="grid gap-2">
        {routes.map((route, i) => (
          <button
            key={route.id}
            type="button"
            aria-pressed={route.id === chosen}
            onClick={() => onChoose(route.id === chosen ? null : route.id)}
            className={cn(
              "flex min-h-11 items-center gap-3 rounded-2xl bg-muted px-3 py-2 text-left text-sm font-semibold outline-none focus-visible:ring-3 focus-visible:ring-ring",
              route.id === chosen && "bg-foreground text-background",
            )}
          >
            <LineSample color={ROUTE_COLORS[i % ROUTE_COLORS.length]} isSketch={isSketch(route)} />
            <span className="grow">{route.name}</span>
            {isSketch(route) && <span className="font-normal">Our sketch</span>}
          </button>
        ))}
      </div>
      <p className="mt-3 text-sm text-muted-foreground">
        Solid line: way up. Dashed line: way down.
        {hasNoDown && " With no dashed line we do not know the way down."}
        {routes.some(isSketch) && " White line with a colored edge: our sketch, not a recorded track."} Heights
        are drawn 1.4 times as tall.
      </p>
      <ul aria-label="Sources of the ground" className="mt-2 text-sm text-muted-foreground">
        {sources.map((s, i) => (
          <li key={i + s.title}>Ground: {link(s.url) ? <Out url={s.url}>{s.title}</Out> : s.title}</li>
        ))}
      </ul>
    </div>
  );
}

function LineSample({ color, isSketch }: { color: string; isSketch: boolean }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 28 10" className="h-2.5 w-7 shrink-0 overflow-visible">
      <path d="M2 5H26" stroke={isSketch ? color : "#ffffff"} strokeWidth="8" strokeLinecap="round" />
      <path d="M2 5H26" stroke={isSketch ? "#ffffff" : color} strokeWidth="4.5" strokeLinecap="round" />
    </svg>
  );
}

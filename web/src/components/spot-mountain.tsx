import { Minus, Mountain, Navigation2, Plus } from "lucide-react";
import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { addCanvas, MapButton, Ridge } from "@/components/mountain-view";
import type { MapState } from "@/components/use-mountain";
import { cn } from "@/lib/utils";
import { groundSources } from "@/scene/pack";
import { type Options, WebGLScene } from "@/scene/scene";

export interface SpotMountainProps {
  /** What a screen reader calls the picture. */
  label: string;
  map: MapState;
  /** The ID of the route that stands out. Null: all look the same. */
  chosen: string | null;
  /** A tap on a line gives its ID, and a tap beside all lines gives null. */
  onChoose(route: string | null): void;
  /** True when the mountain is there to see. A list of its lines makes no sense before. */
  onDrawn?(isDrawn: boolean): void;
  /** The size comes from here. The view fills whatever box it gets. */
  className?: string;
}

/**
 * The mountain of one spot with its routes, to turn and to zoom. It draws in the same way as the
 * map of a resort (src/scene) and knows nothing about the screen around it. Loaded on demand.
 */
export default function SpotMountain({ label, map, chosen, onChoose, onDrawn, className }: SpotMountainProps) {
  const host = useRef<HTMLDivElement>(null);
  const scene = useRef<WebGLScene | null>(null);
  const help = useId();
  const [drawn, setDrawn] = useState<"no" | "3d" | "broken">("no");
  const [view, setView] = useState({ yaw: -Math.PI / 2, home: true });
  const [attempt, setAttempt] = useState(0);
  // A device that is too slow gets a text, until a person insists.
  const [mode, setMode] = useState<"auto" | "slow" | "insist">("auto");
  // No source, no drawing. The check is here, so that no screen around the view can forget it.
  const hasNoSource = map.state === "ready" && !groundSources(map.land.about) && map.id === "";
  const land = map.state === "ready" && !hasNoSource ? map.land : null;
  const choose = useRef(onChoose);
  choose.current = onChoose;

  useEffect(() => {
    const box = host.current;
    if (!box || !land || mode === "slow") return;
    setDrawn("no");
    let isGone = false;
    const clear = () => {
      isGone = true;
      scene.current?.destroy();
      scene.current = null;
      box.replaceChildren();
    };
    const fail = (why: unknown) => {
      if (isGone) return;
      console.warn("no 3D view: " + String(why));
      clear();
      setDrawn("broken");
    };
    const asked = new URLSearchParams(location.search).get("detail");
    const options: Options = {
      still: matchMedia("(prefers-reduced-motion: reduce)").matches,
      detail: asked === "high" || asked === "medium" || asked === "low" ? asked : undefined,
      isBox: true,
      onChoose: (c) => choose.current((c && land.about.routes?.[c.index]?.id) ?? null),
      onView: setView,
      onLost: () => setAttempt((n) => n + 1),
      onSlow: () => mode === "auto" && setMode("slow"),
    };
    try {
      // The graphics chip can fail again and again, so the third try ends it.
      if (attempt > 1) throw new Error("the graphics chip stopped");
      const ground = addCanvas(box, false);
      const top = addCanvas(box, true, help);
      top.setAttribute("aria-label", label);
      const made = new WebGLScene(ground, top, land, options);
      scene.current = made;
      if (made.software && !options.detail && mode === "auto") setMode("slow");
      else
        made.build().then(() => {
          if (isGone) return;
          setDrawn("3d");
          // The button that asked for it is gone, so the view takes the focus.
          if (mode === "insist" && document.activeElement === document.body)
            top.focus({ preventScroll: true });
        }, fail);
    } catch (e) {
      fail(e);
    }
    return clear;
  }, [land, label, attempt, mode, help]);

  const isReady = drawn === "3d" && mode !== "slow";
  useEffect(() => onDrawn?.(isReady), [isReady, onDrawn]);
  useEffect(() => {
    const index = land?.about.routes?.findIndex((r) => r.id === chosen) ?? -1;
    if (isReady) scene.current?.choose(index < 0 ? null : { kind: "route", index });
  }, [chosen, land, isReady]);

  const isLoading = map.state === "loading" || (land !== null && drawn === "no" && mode !== "slow");
  return (
    <section
      aria-label={label}
      aria-busy={isLoading}
      data-spot-map={mode === "slow" ? "slow" : drawn}
      className={cn("sky relative isolate overflow-hidden", className)}
    >
      <div
        ref={host}
        className={cn(
          "absolute inset-0 transition-opacity duration-500 has-[canvas:focus-visible]:ring-4 has-[canvas:focus-visible]:ring-ring has-[canvas:focus-visible]:ring-inset",
          !isReady && "opacity-0",
        )}
      />
      <p id={help} className="sr-only">
        Arrow keys turn and tilt the map, plus and minus change the zoom, and 0 goes back.
      </p>
      {isLoading && (
        <>
          <Ridge className="absolute inset-x-0 bottom-0 h-3/5 w-full animate-pulse text-white/70" />
          <p role="status" className="sr-only">
            Drawing the mountain
          </p>
        </>
      )}
      {map.state === "none" && <Message>We have no map of this spot yet.</Message>}
      {map.state === "failed" && <Message>The map did not load. Try again later.</Message>}
      {hasNoSource && <Message>No 3D view: nobody named the source of this ground.</Message>}
      {land && drawn === "broken" && <Message>This browser cannot draw the 3D mountain.</Message>}
      {land && mode === "slow" && (
        <Message>
          3D is slow on this device.
          <button
            type="button"
            onClick={() => setMode("insist")}
            className="flex min-h-11 items-center rounded-2xl bg-foreground px-4 text-sm font-bold text-background outline-none hover:bg-foreground/90 focus-visible:ring-3 focus-visible:ring-ring focus-visible:ring-offset-2"
          >
            Open the 3D mountain
          </button>
        </Message>
      )}
      {isReady && (
        <div className="glass absolute right-3 bottom-3 grid overflow-hidden rounded-2xl">
          <MapButton
            label={view.home ? "The needle shows north" : "Back to the first view"}
            onClick={() => scene.current?.home()}
          >
            <Navigation2
              className="fill-lift/90 text-lift"
              style={{ rotate: (view.yaw + Math.PI / 2).toFixed(3) + "rad" }}
            />
          </MapButton>
          <MapButton label="Zoom in" onClick={() => scene.current?.zoom(0.72)}>
            <Plus />
          </MapButton>
          <MapButton label="Zoom out" onClick={() => scene.current?.zoom(1.38)}>
            <Minus />
          </MapButton>
        </div>
      )}
    </section>
  );
}

function Message({ children }: { children: ReactNode }) {
  return (
    <div className="absolute inset-0 grid place-content-center justify-items-center gap-3 px-6 text-center font-semibold">
      <Mountain aria-hidden="true" className="size-8 text-muted-foreground" />
      {children}
    </div>
  );
}

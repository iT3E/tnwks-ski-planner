import { Minus, Mountain as Peak, Navigation2, Plus } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { LEVEL_NAMES, LevelMark } from "@/components/level-mark";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import type { MapState } from "@/components/use-mountain";
import { feet, metersToFeet } from "@/lib/words";
import { FlatScene } from "@/scene/flat";
import { liftPath, runPath } from "@/scene/land";
import { type Level, LEVELS, type Lift, type Mountain } from "@/scene/pack";
import { type Choice, type MapScene, type Options, WebGLScene } from "@/scene/scene";

const LIFT_KINDS: Record<string, string> = {
  gondola: "gondola",
  chair_lift: "chairlift",
  magic_carpet: "Moving carpet",
  rope_tow: "Rope tow",
};
export function liftWords(lift: Lift): string {
  const kind = LIFT_KINDS[lift.kind] ?? "Surface lift";
  if (lift.seats) return lift.seats + "-seat " + kind;
  return kind[0].toUpperCase() + kind.slice(1);
}

/** The name and one line of facts for a run or a lift. */
export function wordsOf(land: Mountain, choice: Choice): [string, string] {
  const low = land.about.heights.low_m;
  if (choice.kind === "lift") {
    const lift = land.about.lifts[choice.index];
    const path = liftPath(land, lift);
    const range = [path.low, path.high].map((h) => feet(metersToFeet(h + low)));
    return [lift.name ?? "Lift with no name", liftWords(lift) + ", " + range.join(" to ")];
  }
  const run = land.about.runs[choice.index];
  const path = runPath(land, run);
  const kind = LEVEL_NAMES[run.level] + (run.area ? " open bowl" : " run");
  return [
    run.name ?? "Run with no name",
    kind + ", drops " + feet(metersToFeet(path.high - path.low)),
  ];
}

/** The scene draws on the lower canvas. The top one gets the fingers and the keys. */
export function addCanvas(box: HTMLElement, top: boolean, help = "map-help"): HTMLCanvasElement {
  const canvas = document.createElement("canvas");
  canvas.className = "absolute inset-0 size-full";
  if (top) {
    canvas.className += " touch-pan-y cursor-grab active:cursor-grabbing outline-none";
    canvas.tabIndex = 0;
    canvas.setAttribute("role", "application");
    canvas.setAttribute("aria-roledescription", "map");
    canvas.setAttribute("aria-describedby", help);
  } else canvas.setAttribute("aria-hidden", "true");
  box.append(canvas);
  return canvas;
}

interface Props {
  name: string | null;
  /** The name is the title of the page, so the map does not repeat it. */
  named: boolean;
  map: MapState;
  /** No resort will come, so the map says nothing. The page tells why. */
  idle: boolean;
  choice: Choice | null;
  onChoose(choice: Choice | null): void;
  /** Only the mountain, over the whole box that it stands in, with this room for the page. */
  bare?: { top: number; bottom: number };
}

export function MountainView({ name, named, map, idle, choice, onChoose, bare }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const scene = useRef<MapScene | null>(null);
  const [drawn, setDrawn] = useState<"no" | "3d" | "flat" | "broken">("no");
  const [levels, setLevels] = useState<Level[]>([...LEVELS]);
  const [view, setView] = useState({ yaw: -Math.PI / 2, home: true });
  const [attempt, setAttempt] = useState(0);
  // A device that is too slow for 3D gets the flat map, until a person insists.
  const [mode, setMode] = useState<"auto" | "slow" | "insist">("auto");
  const takeFocus = useRef(false);
  const [hint, setHint] = useState(true);
  const land = map.state === "ready" ? map.land : null;
  const choose = useRef(onChoose);
  choose.current = onChoose;

  useEffect(() => {
    const box = host.current;
    if (!box || !land) return;
    setDrawn("no");
    let gone = false;
    const make = (top: boolean) => addCanvas(box, top);
    const asked = new URLSearchParams(location.search).get("detail");
    const options: Options = {
      still: matchMedia("(prefers-reduced-motion: reduce)").matches,
      detail: asked === "high" || asked === "medium" || asked === "low" ? asked : undefined,
      onChoose: (c) => choose.current(c),
      onView: setView,
      onLost: () => setAttempt((n) => n + 1),
      onSlow: () => mode === "auto" && setMode("slow"),
      front: bare,
    };
    const flat = () => {
      box.replaceChildren();
      const canvas = make(true);
      try {
        scene.current = new FlatScene(canvas, land, options);
        setDrawn("flat");
      } catch {
        setDrawn("broken");
      }
    };
    // The graphics chip can fail again and again, so the third try is flat.
    if (attempt > 1 || asked === "flat" || mode === "slow") flat();
    else {
      try {
        const ground = make(false);
        const top = make(true);
        const made = new WebGLScene(ground, top, land, options);
        if (made.software && !options.detail && mode === "auto") {
          made.destroy();
          setMode("slow");
        } else {
          scene.current = made;
          made.build().then(
            () => {
              if (gone) return;
              setDrawn("3d");
              // The button that asked for it is gone, so the map takes the focus.
              if (takeFocus.current) top.focus({ preventScroll: true });
              takeFocus.current = false;
            },
            (e: Error) => {
              if (gone || e.name === "AbortError") return;
              console.warn("no 3D map: " + e.message);
              made.destroy();
              flat();
            },
          );
        }
      } catch {
        flat();
      }
    }
    return () => {
      gone = true;
      scene.current?.destroy();
      scene.current = null;
      box.replaceChildren();
    };
  }, [land, attempt, mode]);

  useEffect(() => {
    if (drawn === "3d" || drawn === "flat") scene.current?.show(new Set(levels));
  }, [levels, drawn]);
  useEffect(() => {
    if (drawn === "3d" || drawn === "flat") scene.current?.choose(choice);
  }, [choice, drawn]);
  useEffect(() => {
    const top = host.current?.lastElementChild;
    if (name && land) top?.setAttribute("aria-label", name + " with its runs and lifts");
  }, [name, land, drawn]);

  // The hint covers a part of the map, so it goes after the first touch or soon.
  useEffect(() => {
    if (drawn !== "3d") return;
    const timer = setTimeout(() => setHint(false), 7000);
    return () => clearTimeout(timer);
  }, [drawn]);
  useEffect(() => {
    if (choice || !view.home) setHint(false);
  }, [choice, view.home]);

  const zoom = useCallback((factor: number) => scene.current?.zoom(factor), []);
  // With no map there is nothing to switch or to zoom.
  const ready = land !== null && (drawn === "3d" || drawn === "flat");
  const [head, text] = (() => {
    if (idle) return [null, null];
    if (land && choice) return wordsOf(land, choice);
    if (map.state === "none") return [name, "We have no map of this resort yet."];
    if (map.state === "failed") return [name, "The map did not load. Try again later."];
    if (drawn === "broken") return [name, "This browser cannot draw the map."];
    if (!ready) return [name, "Drawing the mountain"];
    if (drawn === "flat")
      return [
        named ? null : name,
        "Seen from above. " +
          (mode === "slow" ? "3D is slow on this device." : "This browser draws no 3D."),
      ];
    if (hint) return [named ? null : name, "Drag to turn. Tap a run or lift."];
    return [named ? null : name, null];
  })();

  if (bare)
    return (
      <div className="absolute inset-0">
        <div
          ref={host}
          data-map={drawn}
          // The flat map has no sky for the numbers, so it stands below them.
          style={{ top: drawn === "flat" ? "min(" + bare.top + "px, 45%)" : 0 }}
          className={
            "absolute inset-x-0 bottom-0 transition-opacity duration-700 has-[canvas:focus-visible]:ring-4 has-[canvas:focus-visible]:ring-white has-[canvas:focus-visible]:ring-inset " +
            (ready ? "opacity-100" : "opacity-0")
          }
        />
        <p id="map-help" className="sr-only">
          Arrow keys turn and tilt the mountain, plus and minus change the zoom, and 0 goes back.
        </p>
      </div>
    );
  return (
    <section
      aria-label="Map of the resort"
      className="sky relative h-[min(57svh,30rem)] min-h-90 w-full overflow-hidden lg:h-full"
    >
      <div
        ref={host}
        data-map={drawn}
        className={
          "absolute inset-0 transition-opacity duration-700 has-[canvas:focus-visible]:ring-4 has-[canvas:focus-visible]:ring-ring has-[canvas:focus-visible]:ring-inset " +
          (ready ? "opacity-100" : "opacity-0")
        }
      />
      <p id="map-help" className="sr-only">
        Arrow keys turn and tilt the map, plus and minus change the zoom, and 0 goes back. A list of
        all runs and lifts is below.
      </p>
      {!ready && map.state !== "none" && map.state !== "failed" && drawn !== "broken" && (
        <Ridge className="absolute inset-x-0 bottom-0 h-3/5 w-full animate-pulse text-white/70" />
      )}
      {(map.state === "none" || map.state === "failed") && (
        <Ridge className="absolute inset-x-0 bottom-0 h-3/5 w-full text-white/70" />
      )}
      {/* The box stays in the page, so that a screen reader hears each change. */}
      <div className="absolute bottom-22 left-3 grid max-w-[calc(100%-5.5rem)] justify-items-start gap-2 lg:bottom-19 lg:left-5">
        <div aria-live="polite">
          {(head || text) && (
            <div className="glass rounded-2xl px-3.5 py-2 text-[13px] leading-snug">
              {head && <strong className="block text-sm font-bold">{head}</strong>}
              {text}
            </div>
          )}
        </div>
        {drawn === "flat" && mode === "slow" && (
          <button
            type="button"
            onClick={() => {
              takeFocus.current = true;
              setMode("insist");
            }}
            className="flex min-h-11 items-center gap-2 rounded-2xl bg-foreground px-4 text-[13px] font-bold text-background outline-none hover:bg-foreground/90 focus-visible:ring-3 focus-visible:ring-ring focus-visible:ring-offset-2"
          >
            <Peak aria-hidden="true" className="size-4" />
            Open the 3D mountain
          </button>
        )}
      </div>
      {ready && (
        <>
          <ToggleGroup
            type="multiple"
            value={levels}
            onValueChange={(v) => setLevels(LEVELS.filter((l) => v.includes(l)))}
            aria-label="Show runs"
            className="glass absolute bottom-9 left-3 rounded-2xl p-0.5 lg:bottom-5 lg:left-5"
          >
            {LEVELS.map((level) => (
              <ToggleGroupItem
                key={level}
                value={level}
                className="h-11 gap-1.5 rounded-[0.85rem]! px-2.5 text-[13px] font-semibold text-foreground hover:bg-white hover:text-foreground data-[state=off]:text-muted-foreground data-[state=off]:line-through data-[state=off]:[&_svg]:opacity-30 data-[state=on]:bg-transparent data-[state=on]:text-foreground"
              >
                <LevelMark level={level} />
                {LEVEL_NAMES[level]}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
          <div className="glass absolute right-3 bottom-9 grid overflow-hidden rounded-2xl lg:right-5 lg:bottom-5">
            {drawn === "3d" && (
              <MapButton
                label={view.home ? "The needle shows north" : "Back to the first view"}
                onClick={() => scene.current?.home()}
              >
                <Navigation2
                  className="fill-lift/90 text-lift"
                  style={{ rotate: (view.yaw + Math.PI / 2).toFixed(3) + "rad" }}
                />
              </MapButton>
            )}
            <MapButton label="Zoom in" onClick={() => zoom(0.72)}>
              <Plus />
            </MapButton>
            <MapButton label="Zoom out" onClick={() => zoom(1.38)}>
              <Minus />
            </MapButton>
          </div>
        </>
      )}
    </section>
  );
}

export function MapButton(props: { label: string; onClick(): void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      aria-label={props.label}
      title={props.label}
      onClick={props.onClick}
      className="grid size-11 place-items-center border-b border-foreground/8 outline-none last:border-0 hover:bg-white focus-visible:bg-white focus-visible:ring-3 focus-visible:ring-ring focus-visible:ring-inset [&_svg]:size-5"
    >
      {props.children}
    </button>
  );
}

/** Soft hills while there is no map. They are no real place. */
export function Ridge({ className }: { className: string }) {
  return (
    <svg viewBox="0 0 400 200" preserveAspectRatio="none" className={className} aria-hidden="true">
      <path
        fill="currentColor"
        opacity=".38"
        d="M0 104C40 88 62 52 96 50c30-2 44 34 78 30 36-4 50-62 92-62 40 0 60 58 134 78v104H0z"
      />
      <path
        fill="currentColor"
        opacity=".6"
        d="M0 146c46-6 70-34 112-32 44 2 58 30 104 26 48-4 66-40 104-36 30 3 50 22 80 30v66H0z"
      />
      <path fill="currentColor" d="M0 178c60-18 110-20 170-10s120 6 230-14v46H0z" />
    </svg>
  );
}

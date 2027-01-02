import { TriangleAlert } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { MadeUpLand } from "@/components/made-up-land";
import { apart, type Point, projection, scaleBar, sides, type Town } from "@/lib/flow";
import { cn } from "@/lib/utils";

export interface Pin {
  id: string;
  point: Point;
  name: string;
  /** What stands in the pin: the number of its row in the list. */
  sign: string;
  /** For a screen reader: the name and what the color says. */
  label: string;
  isFit: boolean;
  /** A High, or a place that may have one. Such a pin never has the color of "fits". */
  hasWarning?: boolean;
}

function useSize() {
  const ref = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  useEffect(() => {
    const box = ref.current;
    if (!box) return;
    const look = () => setSize({ width: box.clientWidth, height: box.clientHeight });
    look();
    const watch = new ResizeObserver(look);
    watch.observe(box);
    return () => watch.disconnect();
  }, []);
  return { ref, size };
}

const HALO = { textShadow: "0 0 3px #fff, 0 0 3px #fff, 0 0 5px #fff, 0 0 5px #fff" };
const NAME = "pointer-events-none absolute top-1/2 -translate-y-1/2 text-[13px] leading-tight whitespace-nowrap";

/** Pins are buttons, so the map works with a keyboard too. The list beside it says the same. */
export function FlowMap(props: {
  label: string;
  pins: Pin[];
  towns: Town[];
  town: string;
  hills: Point[];
  onOpen(id: string): void;
}) {
  const { ref, size } = useSize();
  const { width, height } = size;
  const isWide = width > 500;
  const towns = props.towns;
  const map = projection([...props.pins, ...towns.map((point) => ({ point }))].map((p) => p.point), {
    width,
    height,
    // Room for the names, and for the scale below.
    top: isWide ? 64 : 40,
    side: isWide ? 120 : 56,
    bottom: isWide ? 76 : 48,
  });
  const spots = apart(props.pins.map((p) => map.at(p.point)), 46);
  const names = [
    ...spots.map((s, i) => ({ ...s, name: props.pins[i]?.name ?? "" })),
    ...towns.map((t) => ({ ...map.at(t), name: t.name, isTown: true })),
  ];
  const side = sides(names, width);
  const miles = scaleBar(map.scale, width);
  const nameClass = (at: number, right: string, left: string) => {
    const place = side[at];
    if (!place) return "hidden";
    return { right, left, under: "top-full left-1 -mt-0.5 translate-y-0" }[place];
  };
  return (
    <div ref={ref} role="group" aria-label={props.label} data-map-of-areas className="absolute inset-0 bg-[#d3e3ee]">
      {width > 0 && (
        <>
          <svg aria-hidden="true" width={width} height={height} className="absolute inset-0">
            <MadeUpLand map={map} hills={props.hills} />
            {spots.map((s, i) => {
              const from = map.at(props.pins[i]?.point ?? { lat: 0, lon: 0 });
              return (
                <line key={i} x1={from.x} y1={from.y} x2={s.x} y2={s.y} stroke="#10202f" strokeWidth={1.5} />
              );
            })}
          </svg>
          {towns.map((t, i) => {
            const { x, y } = map.at(t);
            return (
              <span key={t.id} className="absolute" style={{ left: x, top: y }}>
                <span
                  className={cn(
                    "absolute size-2.5 -translate-1/2 rounded-[2px] border border-white",
                    t.id === props.town ? "bg-foreground" : "bg-muted-foreground/70",
                  )}
                />
                <span
                  style={HALO}
                  className={cn(
                    NAME,
                    t.id === props.town ? "font-bold" : "text-muted-foreground",
                    nameClass(spots.length + i, "left-2.5", "right-2.5"),
                  )}
                >
                  {t.name}
                </span>
              </span>
            );
          })}
          {props.pins.map((pin, i) => (
            <button
              key={pin.id}
              type="button"
              data-pin={pin.id}
              aria-label={pin.label}
              onClick={() => props.onOpen(pin.id)}
              style={{ left: spots[i]?.x, top: spots[i]?.y }}
              className="group absolute grid size-11 -translate-1/2 place-items-center rounded-full outline-none focus-visible:ring-3 focus-visible:ring-ring/60"
            >
              <span
                className={cn(
                  "grid place-items-center rounded-full border-2 border-white text-[15px] font-bold text-white shadow-md transition-transform group-hover:scale-110",
                  pin.hasWarning ? "size-9 bg-primary" : pin.isFit ? "size-9 bg-blue" : "size-8 bg-muted-foreground",
                )}
              >
                {pin.sign}
                {pin.hasWarning && (
                  <span data-pin-warning className="absolute -top-0.5 -right-0.5 grid size-5 place-items-center rounded-full bg-background text-foreground shadow-sm">
                    <TriangleAlert aria-hidden="true" className="size-3.5" />
                  </span>
                )}
              </span>
              <span
                aria-hidden="true"
                data-pin-name
                style={HALO}
                className={cn(NAME, pin.isFit ? "font-bold" : "text-muted-foreground", nameClass(i, "left-full", "right-full"))}
              >
                {pin.name}
              </span>
            </button>
          ))}
          <div className="absolute right-3 bottom-3 text-right text-xs font-semibold lg:right-5 lg:bottom-14" style={HALO}>
            {miles} mi
            <div className="mt-0.5 h-1 rounded-full bg-foreground" style={{ width: miles * map.scale }} />
          </div>
        </>
      )}
    </div>
  );
}

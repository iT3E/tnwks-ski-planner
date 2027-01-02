import { ChevronRight } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Timed } from "@/components/timed";
import { CENTERS, type Call, type Resort, type Row } from "@/lib/api";
import { type Dot, placeLabels, tapped, ticks } from "@/lib/chart";
import { duration, inches, known, removedText, spokenDuration } from "@/lib/words";
import { cn } from "@/lib/utils";

const HEIGHT = 320;
const STEPS: Record<string, number> = {
  ArrowRight: 1,
  ArrowUp: 1,
  ArrowLeft: -1,
  ArrowDown: -1,
  Home: -999,
  End: 999,
};
const PAD = { left: 34, right: 10, top: 14, bottom: 26 };

/** Each resort as a dot: up is more new snow, left is a shorter drive. */
export function Compare(props: {
  resorts: Resort[];
  rows: Row[];
  call: Call;
  /** The limit of the first start, in minutes. */
  limit: number;
  onOpen(id: string): void;
}) {
  const { resorts, rows, call, limit } = props;
  const frame = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(350);
  const [tap, setTap] = useState<string | null>(null);
  useEffect(() => {
    const box = frame.current;
    if (!box) return;
    const watch = new ResizeObserver(() => setWidth(Math.max(260, box.clientWidth)));
    watch.observe(box);
    return () => watch.disconnect();
  }, []);

  const minutes = call.drives[0]?.minutes ?? {};
  const all = rows.flatMap((row) => {
    const resort = resorts.find((r) => r.id === row.id);
    return resort ? [{ id: row.id, name: resort.name, row, drive: minutes[row.id] ?? null }] : [];
  });
  const shown = all.flatMap((r) =>
    known(r.drive) && known(r.row.median_in)
      ? [{ ...r, drive: r.drive, snow: r.row.median_in, removed: removedText(call, r.id) }]
      : [],
  );
  const missing = all.filter((r) => !shown.some((s) => s.id === r.id)).map((r) => r.name);

  const up = ticks(Math.max(4, ...shown.map((r) => r.snow)), [1, 2, 3, 5, 10, 20]);
  const across = ticks(Math.max(limit, ...shown.map((r) => r.drive)), [60, 120, 180]);
  const most = { snow: up.at(-1) ?? 1, drive: across.at(-1) ?? 60 };
  const x = (min: number) => PAD.left + (min / most.drive) * (width - PAD.left - PAD.right);
  const y = (snow: number) => HEIGHT - PAD.bottom - (snow / most.snow) * (HEIGHT - PAD.top - PAD.bottom);

  const bySnow = [...shown].sort((a, b) => b.snow - a.snow);
  const chosen =
    shown.find((r) => r.id === tap) ?? shown.find((r) => r.id === call.pick) ?? bySnow[0];
  const byDrive = [...shown].sort((a, b) => a.drive - b.drive || b.snow - a.snow);
  const at = byDrive.findIndex((r) => r.id === chosen?.id);

  // The chosen one and the pick get their name first.
  const rank = (id: string) => (id === chosen?.id ? 0 : id === call.pick ? 1 : 2);
  const dots: Dot[] = [...bySnow]
    .sort((a, b) => rank(a.id) - rank(b.id) || Number(!!a.removed) - Number(!!b.removed))
    .map((r) => ({ id: r.id, name: r.name, x: x(r.drive), y: y(r.snow) }));
  const key = JSON.stringify(dots);
  const labels = useMemo(() => placeLabels(dots, width, HEIGHT - PAD.bottom), [key, width]);

  if (!chosen) {
    return (
      <p className="py-6 text-sm text-muted-foreground">
        No resort has both a forecast and a drive time now.
      </p>
    );
  }
  const values = CENTERS.map((c) => chosen.row.votes[c]?.snow_in).filter(known);
  const low = Math.min(...values);
  const high = Math.max(...values);
  const move = (step: number) => {
    const next = byDrive[Math.min(byDrive.length - 1, Math.max(0, at + step))];
    if (next) setTap(next.id);
  };
  return (
    <div>
      <div
        ref={frame}
        role="slider"
        tabIndex={0}
        aria-label="Resorts by drive time"
        aria-valuemin={1}
        aria-valuemax={byDrive.length}
        aria-valuenow={at + 1}
        aria-valuetext={
          chosen.name + ", " + inches(chosen.snow) + " inches of new snow, " +
          spokenDuration(chosen.drive) + " of drive" + (chosen.removed ? ", " + chosen.removed : "")
        }
        onKeyDown={(e) => {
          const step = STEPS[e.key];
          if (!step) return;
          e.preventDefault();
          move(step);
        }}
        onClick={(e) => {
          const box = e.currentTarget.getBoundingClientRect();
          const next = tapped(dots, e.clientX - box.left, e.clientY - box.top, chosen.id);
          if (next) setTap(next);
        }}
        className="mt-2 cursor-pointer rounded-xl outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        <svg aria-hidden="true" width={width} height={HEIGHT} className="block text-xs select-none">
          <rect
            x={x(limit)}
            y={PAD.top}
            width={Math.max(0, width - PAD.right - x(limit))}
            height={HEIGHT - PAD.top - PAD.bottom}
            className="fill-muted"
          />
          {up.map((v) => (
            <g key={v}>
              <line x1={PAD.left} x2={width - PAD.right} y1={y(v)} y2={y(v)} className="stroke-border" />
              <text x={0} y={y(v) + 4} className="fill-muted-foreground">
                {v} in
              </text>
            </g>
          ))}
          {across.slice(1).map((v) => (
            <text
              key={v}
              x={x(v)}
              y={HEIGHT - 7}
              textAnchor={v === most.drive ? "end" : "middle"}
              className="fill-muted-foreground"
            >
              {duration(v)}
            </text>
          ))}
          <line
            x1={x(limit)}
            x2={x(limit)}
            y1={PAD.top}
            y2={HEIGHT - PAD.bottom}
            strokeDasharray="3 4"
            className="stroke-foreground/60"
          />
          {/* How far the forecasts of the chosen resort are apart. */}
          <line
            x1={x(chosen.drive)}
            x2={x(chosen.drive)}
            y1={y(Math.min(high, most.snow))}
            y2={y(low)}
            strokeWidth={3}
            strokeLinecap="round"
            className="stroke-blue/35"
          />
          {[...dots].reverse().map((d) => {
            const removed = shown.find((r) => r.id === d.id)?.removed;
            const on = d.id === chosen.id;
            return (
              <circle
                key={d.id}
                data-dot={d.id}
                cx={d.x}
                cy={d.y}
                r={on ? 8 : 5.5}
                strokeWidth={on ? 3 : 1.5}
                className={cn("stroke-white", removed ? "fill-[#8fa1b1]" : "fill-blue")}
              />
            );
          })}
          {labels.map((l) => {
            const r = shown.find((s) => s.id === l.id);
            return (
              <text
                key={l.id}
                x={l.x}
                y={l.y}
                textAnchor={l.anchor}
                paintOrder="stroke"
                strokeWidth={3}
                strokeLinejoin="round"
                className={cn(
                  r?.removed ? "fill-muted-foreground stroke-muted" : "fill-foreground stroke-white",
                  (l.id === chosen.id || l.id === call.pick) && "font-bold",
                )}
              >
                {r?.name}
              </text>
            );
          })}
        </svg>
      </div>
      <button
        type="button"
        onClick={() => props.onOpen(chosen.id)}
        className="mt-2 flex min-h-16 w-full items-center gap-3 rounded-xl border px-4 py-3 text-left outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        <span className="min-w-0 flex-1">
          <span className="flex items-center gap-2 text-[15px] leading-tight font-bold">
            {chosen.name}
            {call.pick === chosen.id && (
              <span className="rounded-md bg-blue px-1.5 text-[11px] leading-4.5 font-bold text-white">
                Pick
              </span>
            )}
          </span>
          <span className="mt-1 block text-[13px] leading-snug text-muted-foreground">
            {inches(chosen.snow)} in of new snow, <Timed text={duration(chosen.drive)} /> drive
            {chosen.removed && ", " + chosen.removed}.{" "}
            {values.length > 1
              ? values.length + " forecasts from " + inches(low) + " to " + inches(high) + " in."
              : "Only one forecast."}
          </span>
        </span>
        <span className="flex items-center text-sm font-semibold text-blue">
          Open
          <ChevronRight aria-hidden="true" className="size-4" />
        </span>
      </button>
      {missing.length > 0 && (
        <p className="mt-2 text-[13px] text-muted-foreground">
          Not in the chart, because the snow or the drive is not known: {missing.join(", ")}.
        </p>
      )}
    </div>
  );
}

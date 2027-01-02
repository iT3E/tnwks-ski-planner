import { CircleHelp, Info, Mountain, Snowflake, TriangleAlert, TriangleRight, Wind } from "lucide-react";
import type { ReactNode } from "react";
import { Lines, Out, Soft } from "@/components/detail";
import {
  amount,
  bandText,
  CLASSES,
  cautionCount,
  type Lists,
  limitText,
  linksOf,
  newSnow,
  sentence,
  shortName,
  sourcesText,
  type Spot,
} from "@/lib/backcountry";
import { cn } from "@/lib/utils";
import { clock } from "@/lib/words";

const hour = (iso: string) => clock(iso).replace(":00", "");

// Public danger scale. These five belong to a published rating with its word, nowhere else.
const DANGER: Record<number, string> = {
  1: "#50b848",
  2: "#fff200",
  3: "#f7941e",
  4: "#ed1c24",
  5: "#231f20",
};
export function Dot({ danger, className }: { danger: number; className?: string }) {
  return (
    <span
      aria-hidden="true"
      data-danger={danger}
      className={cn("inline-block size-5 shrink-0 rounded-full border-2 border-foreground", className)}
      style={{ backgroundColor: DANGER[danger] }}
    />
  );
}

// Terrain classes in blue and purple, with stripes as a second cue.
const SWATCH: Record<string, string> = {
  simple: "#a9d6f5",
  challenging: "repeating-linear-gradient(135deg, #10202f 0 1px, #5b7fd6 1px 5px)",
  complex: "repeating-linear-gradient(135deg, #ffffff 0 2.5px, #7a1f8f 2.5px 6px)",
};
export function Swatch({ name }: { name: string }) {
  return (
    <span
      aria-hidden="true"
      className="inline-block size-5 shrink-0 rounded-md border-2 border-foreground"
      style={{ background: SWATCH[name] }}
    />
  );
}

/** Who published it and how long it holds. Goes next to every rating. */
export function Source({ spot }: { spot: Spot }) {
  const { published } = spot;
  if (!published) return null;
  return (
    <>
      {linksOf([{ ...spot, high: null, official_forecast: null }]).map((l) => (
        <div key={l.url} className="text-sm">
          <Out url={l.url}>{l.name}</Out>
        </div>
      ))}
      <p className="text-[13px] leading-snug">
        Valid {hour(published.valid_from)} to {hour(published.valid_to)}
      </p>
    </>
  );
}

function Quiet({ children }: { children: ReactNode }) {
  return (
    <p className="mt-1.5 flex gap-1.5 text-[13px] leading-snug text-muted-foreground">
      <Info aria-hidden="true" className="mt-px size-3.5 shrink-0" />
      <span>{children}</span>
    </p>
  );
}

/** The published word with its source, or why there is none. */
export function Danger({ spot }: { spot: Spot }) {
  const { published } = spot;
  const links = linksOf([spot]);
  if (!published)
    return (
      <div className="min-w-0">
        <p className="text-xl leading-tight font-bold">{spot.high ? "May be High" : "No data"}</p>
        <p className="mt-0.5 text-[13px] leading-snug text-muted-foreground">
          {spot.high
            ? "A newer or higher rating may apply here."
            : sentence(spot.reasons[0]?.text ?? "No data")}
        </p>
        {links.map((l) => (
          <div key={l.url} className="text-sm">
            <Out url={l.url}>{l.name}</Out>
          </div>
        ))}
      </div>
    );
  const isTop = published.danger >= 4;
  const sources = sourcesText(spot);
  return (
    <div className="min-w-0">
      <p
        className={cn(
          "flex w-fit items-center gap-2 text-xl leading-tight font-bold",
          isTop && "rounded-lg bg-primary py-1 pr-3 pl-2 text-primary-foreground",
        )}
      >
        <Dot danger={published.danger} className={isTop ? "border-white" : undefined} />
        {published.word}
      </p>
      <p className="mt-0.5 text-[13px] text-muted-foreground">published danger</p>
      <Source spot={spot} />
      {published.bands_text && <Quiet>{published.bands_text}</Quiet>}
      {sources && <Quiet>{sources}</Quiet>}
    </div>
  );
}

const ICONS: Record<string, typeof Wind> = {
  new_snow: Snowflake,
  strong_wind: Wind,
  wind_moves_snow: Wind,
  steep_ground: TriangleRight,
  harder_terrain_near: Mountain,
};
/** The gray box with our part: class, cautions, snow. */
export function Ours({ spot, className }: { spot: Spot; className?: string }) {
  const name = spot.terrain?.class;
  const slope = name && spot.terrain?.slope_above?.notice;
  const isSaid = spot.reasons.some((r) => r.text === slope);
  const snow = spot.cautions.find((c) => c.code === "new_snow");
  const hasSnow = snow && snow.value !== null && snow.value === spot.new_snow.value;
  return (
    <div className={cn("rounded-xl px-3.5 py-3", className)}>
      <p className="text-[13px] text-muted-foreground">Ours, not from the center</p>
      {name ? (
        <p className="mt-1 flex items-center gap-2 text-[15px] font-bold">
          <Swatch name={name} />
          <span className="flex-1">{CLASSES[name]} terrain</span>
          <span className="shrink-0">{cautionCount(spot)}</span>
        </p>
      ) : (
        <p className="mt-1 text-[15px] font-bold">{cautionCount(spot)}</p>
      )}
      {slope && !isSaid && <p className="mt-1 text-[13px] font-semibold">{slope}</p>}
      {spot.cautions.length > 0 && (
        <ul aria-label="Cautions" className="mt-2 flex flex-wrap gap-1.5">
          {spot.cautions.map((c) => {
            const Icon = ICONS[c.code] ?? TriangleAlert;
            return (
              <li
                key={c.code}
                className="flex items-center gap-1.5 rounded-full bg-background px-2.5 py-1 text-[13px] leading-snug ring-1 ring-border"
              >
                <Icon aria-hidden="true" className="size-3.5 shrink-0" />
                {shortName(c)}
                {c.value !== null && <strong>{amount(c.value, c.unit)}</strong>}
              </li>
            );
          })}
        </ul>
      )}
      {name && spot.cautions.length === 0 && spot.no_caution && (
        <p className="mt-1.5 text-[13px] leading-snug">{sentence(spot.no_caution)}</p>
      )}
      {!hasSnow && (
        <p className="mt-2 flex items-baseline justify-between gap-3 text-[13px]">
          <span className="text-muted-foreground">New snow in three days</span>
          <strong className="text-right">{newSnow(spot)}</strong>
        </p>
      )}
    </div>
  );
}

export const NoRank = () => (
  <span className="shrink-0 text-[13px] leading-5 font-medium text-muted-foreground">No rank</span>
);

/** A framed line for whatever keeps a place out of the order. */
export function Notice({ spot }: { spot: Spot }) {
  const texts = noticeOf(spot);
  if (!texts.length) return null;
  return (
    <div className="flex items-start gap-2 rounded-xl border-2 border-foreground bg-background px-3 py-2 text-[15px] leading-snug font-bold">
      <CircleHelp aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
      <div className="flex-1">
        {texts.map((t) => (
          <p key={t}>{t}</p>
        ))}
      </div>
      <NoRank />
    </div>
  );
}

function noticeOf(spot: Spot): string[] {
  if (spot.rank) return [];
  if (spot.incomplete && spot.high_may_apply) return [spot.high_may_apply];
  if (!spot.published) return [];
  const isHigh = spot.published.danger >= 4;
  const texts = spot.reasons.map((r) => r.text.replace(/^No rank: /, ""));
  // High and Extreme never get a number, so plain "no rank" reasons would only be noise here.
  return [...new Set(texts)]
    .filter((t) => !isHigh || /not known/i.test(t))
    .map((t) => t.charAt(0).toUpperCase() + t.slice(1));
}

function Part({ head, children }: { head: string; children: ReactNode }) {
  return (
    <section className="border-t pt-3 pb-4">
      <h3 className="text-[15px] font-bold">{head}</h3>
      <div className="mt-1.5 grid gap-2 text-sm leading-snug">{children}</div>
    </section>
  );
}

/** The rank is for the whole list of the day, and not for one area. */
/** The rank, or that there is none. The notice says it already when it stands there. */
export function Rank({ spot }: { spot: Spot }) {
  if (!spot.rank) return noticeOf(spot).length ? null : <NoRank />;
  return (
    <p className="flex w-fit items-center rounded-lg bg-primary px-2.5 py-1 text-sm font-bold text-primary-foreground shrink-0 whitespace-nowrap">
      Rank {spot.rank}
    </p>
  );
}

/** What stays in sight with the avalanche part closed: the published danger with its source, and the rank. */
export function AvalancheHead({ spot }: { spot: Spot }) {
  return (
    <div className="mt-3 grid gap-3">
      <Notice spot={spot} />
      <div className="flex items-start justify-between gap-4">
        <Danger spot={spot} />
        <Rank spot={spot} />
      </div>
    </div>
  );
}

/** The avalanche part below its head: our part, then all the reasons. */
export function AvalancheTab({ spot, day }: { spot: Spot; day: Lists }) {
  const { published, terrain } = spot;
  const credits = published?.credits ?? [];
  const reads = [...new Map(credits.map((c) => [c.url, c])).values()];
  const sources = published && sourcesText(spot);
  const snow = spot.new_snow;
  const isMixed = spot.conflicts.some((c) => c.kind === "published_danger");
  return (
    <>
      <div className="mb-5 grid gap-3">
        {spot.rank && <Soft>{sentence(day.call.text)}</Soft>}
        <Ours spot={spot} className="bg-muted" />
      </div>
      <div>
        {(spot.high || spot.high_may_apply) && (
          <Part head="This may be a High">
            <p>{sentence(spot.high?.text ?? spot.high_may_apply ?? "")}</p>
          </Part>
        )}
        {spot.reasons.length > 0 && (
          <Part head={published && published.danger >= 4 ? "What we do not know" : "Why there is no rank"}>
            {spot.reasons.map((r) => (
              <p key={r.code + r.text}>{sentence(r.text)}</p>
            ))}
          </Part>
        )}
        <Part head="The cautions">
          {spot.cautions.map((c) => (
            <div key={c.code}>
              <p className="flex items-baseline justify-between gap-4 font-bold">
                {c.name}
                <span className="shrink-0">{amount(c.value, c.unit)}</span>
              </p>
              <p>{sentence(c.reason)}</p>
              <Soft>{limitText(c)}</Soft>
            </div>
          ))}
          {spot.cautions.length === 0 && (
            <p>{terrain?.class && spot.no_caution ? sentence(spot.no_caution) : "Not known."}</p>
          )}
          {!terrain?.class && <p>Nobody checked the ground here, so this list can be too short.</p>}
        </Part>
        <Part head="New snow in three days">
          <p className="font-bold">{newSnow(spot)}</p>
          <Soft>{sentence(snow.text)}</Soft>
          {snow.counted && <Soft>{sentence(snow.counted.text)}</Soft>}
        </Part>
        {terrain?.class && (
          <Part head="Our terrain class">
            <p className="flex items-center gap-2 font-bold">
              <Swatch name={terrain.class} />
              {CLASSES[terrain.class]} terrain
            </p>
            {terrain.slope_above?.notice && <p>{sentence(terrain.slope_above.notice)}</p>}
            {(terrain.notes ?? []).map((t) => (
              <p key={t}>{sentence(t)}</p>
            ))}
            {terrain.ours && <Soft>{sentence(terrain.ours)}</Soft>}
          </Part>
        )}
        <Part head="What this app cannot know">
          {spot.notes.map((t) => (
            <p key={t}>{t}</p>
          ))}
        </Part>
        <Part head={published ? "The published danger" : "The official forecast"}>
          {reads.map((c) => (
            <Lines
              key={c.url}
              rows={[
                ["Center", c.center],
                ["Issued", hour(c.issued_at)],
                ["Read by this app", hour(c.read_at)],
                ["Valid", hour(c.valid_from) + " to " + hour(c.valid_to)],
              ]}
            />
          ))}
          {credits.length > 0 && (
            <ul className="grid gap-1.5">
              {credits.map((c) => (
                <li key={c.zone + c.band + c.url} className="flex items-center justify-between gap-4">
                  <span className="text-muted-foreground">
                    {c.zone}, {bandText(c.band)}
                  </span>
                  <span className="flex shrink-0 items-center gap-1.5 font-semibold">
                    <Dot danger={c.danger} className="size-4" />
                    {c.rating}
                  </span>
                </li>
              ))}
            </ul>
          )}
          {published?.bands_text && <p>{sentence(published.bands_text)}</p>}
          {isMixed && <p>Two ratings exist for the same band. We use the higher one.</p>}
          {sources && <p className="font-semibold">{sentence(sources)}</p>}
          <Soft>{sentence(day.late)}</Soft>
          {linksOf([spot]).map((l) => (
            <div key={l.url}>
              <Out url={l.url}>{l.name}</Out>
            </div>
          ))}
        </Part>
      </div>
    </>
  );
}

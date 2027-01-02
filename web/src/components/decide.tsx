import { Clock, CloudOff, TriangleAlert } from "lucide-react";
import { type ReactNode, useEffect, useId, useState } from "react";
import { Dot } from "@/components/backcountry-place";
import { Out } from "@/components/detail";
import { Days, SampleBar } from "@/components/flow-parts";
import { ResortAsk } from "@/components/resort-ask";
import { Band, Inline, Section, type Side } from "@/components/sides";
import { Starts } from "@/components/starts";
import { Timed } from "@/components/timed";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { hasSample, useBackcountry } from "@/components/use-backcountry";
import { goTo, type Look, useDecide } from "@/components/use-decide";
import {
  ANY_DRIVE_MIN,
  choicesOf,
  countsText,
  type DayAnswer,
  type DayDanger,
  FACTORS,
  type Fact,
  fittingText,
  gearFor,
  type Part,
  type Place,
  readKept,
  SAMPLE_RESORTS,
  type Settings,
  startSettings,
  toLink,
  type Value,
  warningsAt,
  withPart,
  writeKept,
} from "@/lib/decide";
import { MAY_HIGH } from "@/lib/backcountry";
import { type Kind, KINDS, LIMITS, type Wish } from "@/lib/flow";
import type { Planner } from "@/lib/planner";
import { cn } from "@/lib/utils";
import { clock, duration, longDay } from "@/lib/words";

const AMBER = "rounded-xl bg-[#fdf0cf] px-3.5 py-3 text-base leading-snug font-semibold";
const SMALL = "text-[15px] leading-snug text-muted-foreground";

/** One answer of a few. A second tap on it changes nothing. */
function Choice<T extends string>(props: {
  label: string;
  value: T | null;
  options: [value: T, text: string][];
  onValue(value: T): void;
}) {
  const id = useId();
  return (
    <div>
      <p id={id} className="text-[17px] leading-snug font-bold">
        {props.label}
      </p>
      <ToggleGroup
        type="single"
        rovingFocus={false}
        aria-labelledby={id}
        value={props.value ?? ""}
        onValueChange={(v) => v && props.onValue(v as T)}
        className="mt-2 flex w-full gap-1.5"
      >
        {props.options.map(([value, text]) => (
          <ToggleGroupItem
            key={value}
            value={value}
            className="h-auto min-h-11.5 min-w-0 flex-1 rounded-xl! border border-input bg-background px-1.5 text-[15px] leading-tight font-semibold whitespace-normal hover:bg-muted hover:text-foreground focus-visible:ring-3 data-[state=on]:border-foreground data-[state=on]:bg-foreground data-[state=on]:text-background"
          >
            {text}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
    </div>
  );
}

const hour = (iso: string) => clock(iso).replace(":00", "");
/** Who published the rating and how long it holds, and the link to the official forecast. */
function Credits({ danger }: { danger: DayDanger }) {
  const rows = new Map(danger.credits.map((c) => [[c.url, c.valid_from, c.valid_to].join(" "), c]));
  const isNamed = danger.credits.some((c) => c.url === danger.official_forecast);
  return (
    <>
      {[...rows].map(([key, c]) => (
        <div key={key} className="text-sm font-normal">
          {/* A long name takes two lines, and the time of the rating must not touch them. */}
          <div className="py-1.5 leading-snug">
            <Out url={c.url}>{c.center}</Out>
          </div>
          <p className="text-[13px] leading-snug">
            Valid {hour(c.valid_from)} to {hour(c.valid_to)}
          </p>
        </div>
      ))}
      {!isNamed && (
        <div className="text-sm font-normal">
          <Out url={danger.official_forecast}>Official forecast</Out>
        </div>
      )}
    </>
  );
}

/** The published level with its word and its credit. With no level there is none of our own. */
function Published({ danger }: { danger: DayDanger }) {
  return (
    <div data-day-danger>
      {danger.level !== null && (
        <p className="flex items-center gap-2 text-xl leading-tight font-bold">
          <Dot danger={danger.level} />
          {danger.word}
        </p>
      )}
      {danger.level !== null && <p className={"mt-0.5 " + SMALL}>published danger</p>}
      <Credits danger={danger} />
    </div>
  );
}

const Warning = ({ text }: { text: string }) => <p className={AMBER}>{text}</p>;

/** A drive has one form on the whole page. Every other text stands here as it came. */
const textOf = (value: Value, isMissing: boolean) =>
  value.unit === "min" && typeof value.value === "number"
    ? duration(value.value)
    : (value.text ?? (isMissing ? "" : ""));

function Cell({ whose, tag, isAgainst, children }: { whose: string; tag: string | null; isAgainst?: boolean; children: ReactNode }) {
  return (
    <div className={cn("min-w-0 rounded-[0.625rem] px-2.5 py-2", tag && (isAgainst ? "bg-[#fbe3dc]" : "bg-[#fdf0cf]"))}>
      <span className="sr-only">{whose}: </span>
      {tag && (
        <span className={cn("block text-sm font-semibold", isAgainst ? "text-[#8a2a12]" : "text-[#6b4a00]")}>{tag}</span>
      )}
      <div className="text-[19px] leading-tight font-bold">{children}</div>
    </div>
  );
}

/** One fact: both values, what it does, and the warnings that belong to it. */
function FactRow({ fact, answer }: { fact: Fact; answer: DayAnswer }) {
  const isDanger = fact.factor === "avalanche_danger";
  // Wind and danger only ever count against the tour. They are no point for the resort.
  const isAgainst = isDanger || fact.factor === "wind";
  const here = textOf(fact.resort, fact.missing);
  const there = textOf(fact.tour, fact.missing);
  return (
    <li data-fact={fact.factor} className="border-t py-3.5">
      <h3 className="px-2.5 text-[15px] font-semibold text-muted-foreground">
        {fact.label}
        {fact.weight === "a_lot" && ", matters a lot"}
      </h3>
      <div className="mt-1 grid grid-cols-2 gap-3">
        <Cell whose="Resort" tag={fact.side === "resort" && !isAgainst ? "Edge" : null}>
          <Timed text={here} />
        </Cell>
        <Cell
          whose="Tour"
          tag={fact.side === "backcountry" ? "Edge" : fact.side && isAgainst ? "Against it" : null}
          isAgainst={isAgainst}
        >
          {isDanger && answer.danger ? (
            <>
              {answer.danger.level === null && <p>{there}</p>}
              <Published danger={answer.danger} />
            </>
          ) : (
            <Timed text={there} />
          )}
        </Cell>
      </div>
      <p className={"mt-1.5 px-2.5 " + SMALL}>{fact.text}</p>
      <div className="mt-2 grid gap-2 empty:hidden">
        {warningsAt(answer, fact.factor).slice(99).map((w) => (
          <Warning key={w.code} text={w.text} />
        ))}
      </div>
    </li>
  );
}

const Compared = (props: { head: string; name: string; text?: string; minutes: number | null }) => (
  <div className="min-w-0 px-2.5">
    <p className="text-[15px] leading-snug text-muted-foreground">{props.head}</p>
    <h2 className="text-lg leading-tight font-bold">{props.name}</h2>
    {props.text && <p className={"mt-0.5 " + SMALL}>{props.text}</p>}
    <p className="mt-1 text-[15px] leading-snug font-semibold">
      Your drive: {props.minutes === null ? "not known" : <Timed text={duration(props.minutes)} />}
    </p>
  </div>
);

/** What the call stands on. */
function Reasons({ answer, isAnyDrive }: { answer: DayAnswer; isAnyDrive: boolean }) {
  const { resort, tour, facts, forecasts } = answer;
  // The score of the server, and no sum of this page.
  const at = 50 + Math.max(-3, Math.min(3, answer.score)) * 15;
  const rest = warningsAt(answer, null).slice(99);
  return (
    <>
      {facts.length > 0 && (
        <div aria-hidden="true" data-scale className="mt-7">
          <div className="relative h-3.5 rounded-full bg-[linear-gradient(90deg,var(--blue),#dfe8ed_50%,var(--ink))]">
            <i
              className="absolute -top-1.75 -ml-3.5 size-7 rounded-full border-4 border-white bg-[#f5b83d] shadow-md"
              style={{ left: at + "%" }}
            />
          </div>
          <p className="mt-3 flex justify-between text-base font-semibold">
            <span>Resort</span>
            <span>Backcountry</span>
          </p>
        </div>
      )}
      {(resort || tour) && (
        <div data-sides className="mt-6 grid grid-cols-2 gap-3 pb-4">
          {resort ? (
            <Compared
              head={resort.is_pick ? "Best resort" : "Closest resort"}
              name={resort.name}
              minutes={resort.drive_min}
            />
          ) : (
            <span />
          )}
          {tour && <Compared head="Closest tour that fits" name={tour.name} text={tour.route_name} minutes={tour.drive_min} />}
        </div>
      )}
      {facts.length > 0 && (
        <ul className="border-b">
          {facts.map((f) => (
            <FactRow key={f.factor} fact={f} answer={answer} />
          ))}
        </ul>
      )}
      <div className="mt-4 grid gap-2.5">
        {rest.map((w) => (
          <Warning key={w.code} text={w.text} />
        ))}
        {forecasts?.text && <p className="text-base leading-snug">{forecasts.text}</p>}
        {tour && (
          <p data-fitting className={SMALL}>
            {fittingText(tour)}.{isAnyDrive && " Any drive means up to 10 hours here."}
            {tour.fitting > 1 && " Closest does not always mean best."}
          </p>
        )}
        {answer.sample && (
          <p className={SMALL}>The resorts here are made up, like the tours. The resort side has other ones.</p>
        )}
      </div>
    </>
  );
}

const Box = ({ icon, head, text, children }: { icon: ReactNode; head: string; text: string; children?: ReactNode }) => (
  <div className="grid justify-items-start gap-3">
    {icon}
    <h2 className="text-[28px] leading-tight font-extrabold tracking-tight">{head}</h2>
    <p className="text-[17px] leading-snug">{text}</p>
    {children}
  </div>
);

/** No failed read, wrong clock or ended time takes a High away without a word. */
const HighBefore = ({ high }: { high: NonNullable<Look["high"]> }) => (
  <div data-high-before className={cn(AMBER, "mt-4")}>
    {high.danger ? (
      <>
        <p className="mb-2">No newer answer yet. The last one for this day had:</p>
        <Published danger={high.danger} />
      </>
    ) : (
      <>
        <p>{MAY_HIGH}.</p>
        <Out url={high.url}>Official forecast</Out>
      </>
    )}
  </div>
);

/** The call in the words of the server, with each open condition. Or why there is none. */
function CallPart({ look, date }: { look: Look; date: string }) {
  return (
    <>
      <CallText look={look} date={date} />
      {look.high && <HighBefore high={look.high} />}
    </>
  );
}
function CallText({ look, date }: { look: Look; date: string }) {
  const { state, answer } = look;
  if (state === "loading")
    return (
      <div role="status" aria-label="Loading" className="grid gap-3">
        <Skeleton className="h-5 w-1/2" />
        <Skeleton className="h-10 w-4/5" />
        <Skeleton className="h-12 w-full" />
      </div>
    );
  if (state === "clock")
    return (
      <Box
        icon={<Clock aria-hidden="true" />}
        head="Check the clock of this device"
        text="It does not fit the clock of our server, so we cannot tell if an avalanche rating still holds. There is no comparison until it does."
      />
    );
  if (state === "ended")
    return (
      <Box
        icon={<Clock aria-hidden="true" />}
        head="This answer has ended"
        text="The time of its avalanche rating is over. We ask our server again."
      />
    );
  if (!answer)
    return (
      <Box
        icon={<CloudOff aria-hidden="true" />}
        head="No answer"
        text="We could not compare the two sides for this day."
      >
        <Button onClick={look.retry} className="min-h-11">
          Try again
        </Button>
      </Box>
    );
  return (
    <>
      <p className="text-[17px] text-muted-foreground">For {longDay(date)}</p>
      <h2 className="mt-1 text-[34px] leading-[1.1] font-extrabold tracking-[-0.03em] text-balance">{answer.headline}</h2>
      <p className="mt-2.5 text-[17px] leading-snug">{answer.text}</p>
      {/* With no facts there is no row for the danger. Then it stands here, before any question. */}
      {answer.danger && !answer.facts.length && (
        <section aria-label="Avalanche danger" className="mt-4 border-t pt-4">
          <Published danger={answer.danger} />
        </section>
      )}
      {answer.conditions.length > 0 && (
        <ul data-conditions className="mt-4 grid gap-2 rounded-2xl border-2 border-foreground px-4 py-3.5">
          {answer.conditions.map((c) => (
            <li key={c.code} className="flex gap-2.5 text-base leading-snug font-bold">
              <TriangleAlert aria-hidden="true" className="mt-0.5 size-5 shrink-0" />
              {c.text}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

/** What counts, how much, and the passes. */
function Weights(props: { settings: Settings; resorts: [id: string, name: string][]; onSettings(next: Settings): void }) {
  const { settings, onSettings } = props;
  const { weights, passes } = settings;
  const [link, setLink] = useState<{ url: string; isCopied: boolean } | null>(null);
  useEffect(() => setLink(null), [settings]);
  const share = () => {
    const url = location.origin + location.pathname + toLink(settings);
    Promise.resolve()
      .then(() => navigator.clipboard.writeText(url))
      .then(
        () => setLink({ url, isCopied: true }),
        () => setLink({ url, isCopied: false }),
      );
  };
  const toggle = (id: string) => {
    const now = passes ?? [];
    onSettings({ ...settings, passes: now.includes(id) ? now.filter((p) => p !== id) : [...now, id] });
  };
  const chip =
    "min-h-11.5 rounded-xl border border-input px-3.5 text-[15px] font-semibold outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring aria-pressed:border-foreground aria-pressed:bg-foreground aria-pressed:text-background";
  return (
    <div className="grid gap-5 pb-2">
      {FACTORS.map(([factor, label]) => (
        <div key={factor} data-weight={factor}>
          <Choice
            label={label}
            value={weights[factor]}
            options={choicesOf(factor)}
            onValue={(weight) => onSettings({ ...settings, weights: { ...weights, [factor]: weight } })}
          />
          {factor === "avalanche_danger" && (
            <p className={"mt-1.5 " + SMALL}>It always counts. With High or Extreme there is no tour, whatever you choose here.</p>
          )}
          {factor === "weekend_or_holiday" && (
            <p className={"mt-1.5 " + SMALL}>It counts for a tour. This is the calendar, not a number of people.</p>
          )}
          {factor === "ticket_cost" && <p className={"mt-1.5 " + SMALL}>With no pass for the resort it counts for a tour.</p>}
        </div>
      ))}
      <div data-passes role="group" aria-labelledby="passes-name">
        <p id="passes-name" className="text-[17px] leading-snug font-bold">
          Passes of your group
        </p>
        <p className={"mt-1 " + SMALL}>
          {weights.ticket_cost === "no" ? "They count only when the ticket cost matters." : "The app knows no price."}
        </p>
        <div className="mt-2 flex flex-wrap gap-1.5">
          <button
            type="button"
            aria-pressed={passes !== null && !passes.length}
            onClick={() => onSettings({ ...settings, passes: [] })}
            className={chip}
          >
            No pass
          </button>
          {props.resorts.map(([id, name]) => (
            <button key={id} type="button" aria-pressed={passes?.includes(id) ?? false} onClick={() => toggle(id)} className={chip}>
              {name}
            </button>
          ))}
        </div>
      </div>
      <div className="grid justify-items-start gap-2">
        <Button onClick={share} className="min-h-11.5 rounded-xl px-5 text-base font-bold">
          Copy a link with these settings
        </Button>
        <p role="status" className="text-base leading-snug font-semibold empty:hidden">
          {link && (link.isCopied ? "Link copied." : "Copy this link:")}
        </p>
        {link && !link.isCopied && (
          <input
            readOnly
            aria-label="The link"
            value={link.url}
            onFocus={(e) => e.target.select()}
            className="h-11.5 w-full rounded-xl border border-input px-3 text-base"
          />
        )}
        <p className={SMALL}>
          The link holds the weights and the passes. It never holds your answer on gear and training, your start or the
          day.
        </p>
        <Button variant="outline" onClick={() => onSettings(startSettings())} className="min-h-11.5 rounded-xl px-5 text-base">
          Back to the start values
        </Button>
        <p className={SMALL}>All of this stays on this phone. Our server uses it for one answer and does not keep it.</p>
      </div>
    </div>
  );
}

interface Asking {
  /** The sentence in the band: how far, and from where. */
  ask: ReactNode;
  days: string[];
  date: string | null;
  onDay(date: string): void;
  starts: Place[];
  kind: Kind;
  onKind(kind: Kind): void;
  resorts: [id: string, name: string][];
  /** Stands in place of the answer while there is no question to ask. */
  instead: ReactNode;
  isSample: boolean;
}
interface Ways {
  link: Part | null;
  onSide(side: Side): void;
}

function Screen(props: Asking & Ways) {
  const { date, kind, isSample } = props;
  const [own, setOwn] = useState(readKept);
  const [linked, setLinked] = useState(() => props.link && withPart(own, props.link));
  const [isOpen, setOpen] = useState(false);
  useEffect(() => {
    if (props.link) setLinked(withPart(own, props.link));
  }, [props.link]);
  useEffect(() => {
    scrollTo(0, 0);
    document.querySelector<HTMLElement>("[data-headline]")?.focus({ preventScroll: true });
  }, []);
  const settings = linked ?? own;
  const keep = (next: typeof own) => {
    setOwn(next);
    writeKept(next);
  };
  // The settings of a link are not kept before the person says so.
  const change = (next: Settings) => (linked ? setLinked(next) : keep({ ...own, ...next }));
  const closeLink = () => {
    setLinked(null);
    goTo("#day", false);
  };
  const ready = date ? gearFor(own, date) : null;
  const isAsked = date !== null && props.starts.length > 0 && !props.instead;
  const look = useDecide(
    isSample,
    isAsked
      ? {
          date,
          starts: props.starts,
          kind,
          weights: settings.weights,
          group: { gear_and_training: ready, passes: settings.passes },
        }
      : null,
  );
  const { answer } = look;
  return (
    <div data-day-screen className="md:min-w-[1024px]">
      <Band side={null} onSide={props.onSide}>
        <h1 tabIndex={-1} data-headline className="mt-4 text-[30px] leading-[1.1] font-extrabold tracking-[-0.03em] outline-none">
          Resort or backcountry?
        </h1>
        {props.ask}
        {date && <Days days={props.days} day={date} onDay={props.onDay} />}
      </Band>
      <main className="max-w-180 px-5 pt-6 pb-24 lg:max-w-300 lg:px-7">
        {linked && (
          <section aria-label="Settings of a link" className="mb-5 rounded-2xl bg-muted px-4 py-3.5">
            <p className="text-base leading-snug font-semibold">
              What matters here came with a link. Your own settings are still on this phone.
            </p>
            <div className="mt-2.5 flex flex-wrap gap-2">
              <Button
                className="min-h-11"
                onClick={() => {
                  keep({ ...own, ...linked });
                  closeLink();
                }}
              >
                Keep these
              </Button>
              <Button variant="outline" className="min-h-11" onClick={closeLink}>
                Use mine
              </Button>
            </div>
          </section>
        )}
        {props.instead ?? (
          <div className="lg:grid lg:grid-cols-2 lg:grid-rows-[auto_1fr] lg:gap-x-12">
            <div>
              <section data-day-call={answer?.call ?? look.state} aria-label="Resort or backcountry" aria-live="polite">
                {date && <CallPart look={look} date={date} />}
              </section>
              {date && (
                <section data-gear className="mt-5 rounded-2xl bg-muted px-4 py-3.5">
                  <Choice
                    label="Does everyone who comes have avalanche gear and training?"
                    value={ready === null ? null : ready ? "yes" : "no"}
                    options={[
                      ["yes", "Yes, everyone"],
                      ["no", "No"],
                    ]}
                    onValue={(v) => keep({ ...own, gear: { date, ready: v === "yes" } })}
                  />
                  <p className={"mt-2 " + SMALL}>For this day only. We ask again for each other day.</p>
                </section>
              )}
            </div>
            <div className="lg:col-start-2 lg:row-span-2 lg:row-start-1 lg:-mt-5">
              {answer && <Reasons answer={answer} isAnyDrive={props.starts.some((s) => s.limit_min >= ANY_DRIVE_MIN)} />}
            </div>
            <div>
              <div className="mt-5 grid auto-cols-fr grid-flow-col gap-2.5">
                <Button onClick={() => props.onSide("resorts")} className="h-auto min-h-13.5 rounded-[0.875rem] bg-blue text-base font-bold text-white hover:bg-blue/90">
                  See resorts
                </Button>
                {answer?.tour && (
                  <Button
                    onClick={() => (isSample ? goTo("#backcountry/place/" + answer.tour?.place) : props.onSide("backcountry"))}
                    className="h-auto min-h-13.5 rounded-[0.875rem] bg-[var(--ink)] text-base font-bold text-white hover:bg-[var(--ink)]/90"
                  >
                    {isSample ? "See this tour" : "See the backcountry"}
                  </Button>
                )}
              </div>
              <p data-ask className="mt-6 mb-5 text-[19px] leading-snug">
                For a tour, I want{" "}
                <Inline
                  isOnWhite
                  label="Kind of day"
                  value={kind}
                  options={Object.entries(KINDS).map(([id, one]) => [id, one.say])}
                  onValue={(next) => props.onKind(next as Kind)}
                />
              </p>
              <Section id="weights" name="What matters to your group" answer={"Counts: " + countsText(settings)} isOpen={isOpen} onOpen={setOpen}>
                <Weights settings={settings} resorts={props.resorts} onSettings={change} />
              </Section>
            </div>
          </div>
        )}
      </main>
      {isSample && <SampleBar />}
    </div>
  );
}

const Waits = () => (
  <div role="status" aria-label="Loading" className="grid gap-3">
    <Skeleton className="h-10 w-4/5" />
    <Skeleton className="h-28 w-full" />
  </div>
);
const Failed = ({ onRetry }: { onRetry(): void }) => (
  <Box icon={<CloudOff aria-hidden="true" />} head="No answer" text="We could not compare the two sides.">
    <Button onClick={onRetry} className="min-h-11">
      Try again
    </Button>
  </Box>
);

/** Invented tours with invented resorts. The filters are the ones of the backcountry side. */
function OfSample(props: Ways & { first: string | null; asked: Partial<Wish>; onAsked(next: Partial<Wish>): void }) {
  const { answer, failed, retry } = useBackcountry();
  const { asked, onAsked } = props;
  const days = answer?.days.map((d) => d.ski_day) ?? [];
  const date = [asked.date, props.first].find((d) => d && days.includes(d)) ?? days[0] ?? null;
  const town = asked.town ?? answer?.starts[0]?.id ?? "";
  const limit = asked.limit === undefined ? 180 : asked.limit;
  return (
    <Screen
      {...props}
      isSample
      instead={answer ? null : failed ? <Failed onRetry={retry} /> : <Waits />}
      days={days}
      date={date}
      onDay={(next) => onAsked({ ...asked, date: next })}
      starts={[{ town, limit_min: limit ?? ANY_DRIVE_MIN }]}
      kind={asked.kind ?? "gentler"}
      onKind={(kind) => onAsked({ ...asked, kind })}
      resorts={SAMPLE_RESORTS}
      ask={
        answer && (
          <p data-ask className="mt-1.5 text-xl leading-[1.42] font-medium text-[#e6eef5]">
            Within{" "}
            <Inline
              label="Longest drive"
              value={String(limit)}
              options={LIMITS.map(([text, value]) => [String(value), text])}
              onValue={(v) =>
                onAsked({ ...asked, limit: LIMITS.find(([, value]) => String(value) === v)?.[1] ?? null })
              }
            />{" "}
            of{" "}
            <Inline
              label="Driving from"
              value={town}
              options={answer.starts.map((t) => [t.id, t.name])}
              onValue={(next) => onAsked({ ...asked, town: next })}
            />
          </p>
        )
      }
    />
  );
}

/** Real resorts with the list of places. The starts and the day are the ones of the resort side. */
function OfPlan({ plan, ...props }: Ways & { plan: Planner; asked: Partial<Wish>; onAsked(next: Partial<Wish>): void }) {
  const { data, day, starts } = plan;
  const noStart = (
    <>
      <h2 className="mb-4 text-[28px] leading-tight font-extrabold tracking-tight">Say where you start</h2>
      <Starts starts={starts} onStarts={plan.setStarts} />
    </>
  );
  return (
    <Screen
      {...props}
      isSample={false}
      instead={!data ? plan.failed ? <Failed onRetry={plan.retry} /> : <Waits /> : starts.length ? null : noStart}
      days={data?.days.map((d) => d.date) ?? []}
      date={day}
      onDay={plan.setDay}
      starts={starts.map(({ lat, lon, limit_min }) => ({ lat, lon, limit_min }))}
      kind={props.asked.kind ?? "any"}
      onKind={(kind) => props.onAsked({ ...props.asked, kind })}
      resorts={(data?.resorts ?? []).map((r) => [r.id, r.name])}
      ask={starts.length > 0 && <ResortAsk starts={starts} onStarts={plan.setStarts} isShort />}
    />
  );
}

/** The screen "Resort or backcountry?". The two sides stay apart: this one only compares them. */
export default function Decide(
  props: Ways & { plan: Planner; asked: Partial<Wish>; onAsked(next: Partial<Wish>): void },
) {
  const { plan, ...rest } = props;
  return hasSample() ? <OfSample {...rest} first={plan.day} /> : <OfPlan {...rest} plan={plan} />;
}

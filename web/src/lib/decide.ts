// The screen "Resort or backcountry?". The server makes the call (docs/day-call.md). Here are the
// question, what this phone keeps, and the checks of an answer. Nothing here works out a call.
import { WORDS } from "./backcountry.ts";
import type { Kind } from "./flow.ts";
import { secure } from "./words.ts";

export type Weight = "no" | "matters" | "a_lot";
/** Name, label and start value. The same as on the server: tests/test_decide_page.py compares them. */
export const FACTORS = [
  ["new_snow", "New snow", "matters"],
  ["drive", "Drive", "matters"],
  ["wind", "Wind", "matters"],
  ["avalanche_danger", "Avalanche danger", "matters"],
  ["weekend_or_holiday", "Weekend or holiday", "no"],
  ["ticket_cost", "Ticket cost", "no"],
] as const;
export type Factor = (typeof FACTORS)[number][0];
export type Weights = Record<Factor, Weight>;
const ALL: [Weight, string][] = [
  ["no", "Doesn’t matter"],
  ["matters", "Matters"],
  ["a_lot", "Matters a lot"],
];
/** The danger always counts, so "Doesn’t matter" is no choice there. */
export const choicesOf = (factor: Factor) => (factor === "avalanche_danger" ? ALL.slice(1) : ALL);

/** passes: the resorts that the group has a pass for. Null is not answered, and [] is none. */
export interface Settings {
  weights: Weights;
  passes: string[] | null;
}
export const startSettings = (): Settings => ({
  weights: Object.fromEntries(FACTORS.map(([factor, , weight]) => [factor, weight])) as Weights,
  passes: null,
});
const isId = (id: unknown): id is string => typeof id === "string" && /^[a-z0-9-]{1,64}$/.test(id);
const MAX_PASSES = 60;
/** The valid part of what a phone or a link holds. It can be old or broken. Passes are null when nobody
 * said anything that holds: a list of broken names is not "No pass". */
export interface Part {
  weights: Partial<Weights>;
  passes: string[] | null;
}
function validPart(raw: { weights?: Partial<Record<Factor, unknown>>; passes?: unknown }): Part {
  const weights: Partial<Weights> = {};
  for (const [factor] of FACTORS) {
    const found = choicesOf(factor).find(([weight]) => weight === raw.weights?.[factor]);
    if (found) weights[factor] = found[0];
  }
  const given = Array.isArray(raw.passes) ? raw.passes : null;
  const ids = [...new Set(given?.filter(isId))].slice(0, MAX_PASSES);
  return { weights, passes: given && (ids.length || !given.length) ? ids : null };
}
/** Puts the valid part over settings that are there. The rest of them stays. */
export const withPart = (own: Settings, part: Part): Settings => ({
  weights: { ...own.weights, ...part.weights },
  passes: part.passes ?? own.passes,
});

/** "new snow (a lot), drive". For the line of the closed section. */
export const countsText = ({ weights }: Settings) =>
  FACTORS.filter(([factor]) => weights[factor] !== "no")
    .map(([factor, label]) => label.toLowerCase() + (weights[factor] === "a_lot" ? " (a lot)" : ""))
    .join(", ");

const START = "#day";
/** The settings stand after the #, so no server ever gets them. The answer on gear and training, the
 * start and the day are never in a link. */
export function toLink({ weights, passes }: Settings): string {
  const all = new URLSearchParams(FACTORS.map(([factor]) => [factor, weights[factor]]));
  if (passes) all.set("passes", passes.join(","));
  return START + "?" + all.toString();
}
/** Is this the address of the screen, and which settings came with it? Null when none of them is valid. */
export function fromLink(hash: string): { isOpen: boolean; settings: Part | null } {
  if (hash === START) return { isOpen: true, settings: null };
  if (!hash.startsWith(START + "?")) return { isOpen: false, settings: null };
  const all = new URLSearchParams(hash.slice(START.length + 1));
  const weights = Object.fromEntries(FACTORS.map(([factor]) => [factor, all.get(factor)]));
  // "passes=" is a link of a group with no pass.
  const passes = all.get("passes");
  const part = validPart({ weights, passes: passes === "" ? [] : passes?.split(",") });
  const isEmpty = !Object.keys(part.weights).length && !part.passes;
  return { isOpen: true, settings: isEmpty ? null : part };
}

const KEY = "ski.daycall";
/** The people can differ from day to day, so the answer on gear and training holds for one day. */
export interface Kept extends Settings {
  gear: { date: string; ready: boolean } | null;
}
export function fairKept(text: string | null): Kept {
  try {
    const raw = (JSON.parse(text ?? "{}") ?? {}) as Partial<Kept>;
    const { date, ready } = raw.gear ?? {};
    const gear = typeof date === "string" && typeof ready === "boolean" ? { date, ready } : null;
    return { ...withPart(startSettings(), validPart(raw)), gear };
  } catch {
    return { ...startSettings(), gear: null };
  }
}
export function readKept(): Kept {
  try {
    return fairKept(localStorage.getItem(KEY));
  } catch {
    return fairKept(null);
  }
}
export function writeKept(kept: Kept): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(kept));
  } catch {
    // A private window can refuse. The page works until it closes.
  }
}
export const gearFor = ({ gear }: Kept, date: string) => (gear?.date === date ? gear.ready : null);

/** "Any drive" is ten hours for the server. */
export const ANY_DRIVE_MIN = 600;
export type Place = { town: string; limit_min: number } | { lat: number; lon: number; limit_min: number };
export interface Question {
  date: string;
  starts: Place[];
  kind: Kind;
  weights: Weights;
  group: { gear_and_training: boolean | null; passes: string[] | null };
}

/** The invented resorts of the sample, for the question on passes. */
export const SAMPLE_RESORTS: [id: string, name: string][] = [
  ["sample-hill", "Sample Hill Resort"],
  ["sample-basin", "Sample Basin Resort"],
  ["sample-summit", "Sample Summit Resort"],
];

interface Said {
  code: string;
  text: string;
}
export interface Value {
  value: number | string | boolean | null;
  unit: string | null;
  text: string | null;
}
export interface Fact {
  factor: string;
  label: string;
  weight: Weight;
  side: "resort" | "backcountry" | null;
  size: number;
  missing: boolean;
  resort: Value;
  tour: Value;
  text: string;
}
export interface DayCredit {
  center: string;
  url: string;
  valid_from: string;
  valid_to: string;
}
export interface DayDanger {
  state: string;
  level: number | null;
  word: string | null;
  credits: DayCredit[];
  official_forecast: string | null;
}
export interface Tour {
  place: string;
  name: string;
  route_name: string;
  drive_min: number | null;
  fitting: number;
  drive_not_known: number;
}
export interface DayAnswer {
  schema: number;
  date: string;
  sample: boolean;
  sample_text: string | null;
  call: "resort" | "backcountry" | "backcountry_if" | "close" | "no_call";
  reason: string;
  score: number;
  headline: string;
  text: string;
  conditions: Said[];
  warnings: Said[];
  resort: { id: string; name: string; is_pick: boolean; drive_min: number | null } | null;
  tour: Tour | null;
  danger: DayDanger | null;
  facts: Fact[];
  forecasts: { text: string | null } | null;
  good_until: string | null;
}

const CALLS = ["resort", "backcountry", "backcountry_if", "close", "no_call"];
const isText = (text: unknown): text is string => typeof text === "string" && text.trim() !== "";
const hasText = (one: Said | Fact | null) => isText(one?.text);
const isFull = (c: DayCredit | null) =>
  !!c && isText(c.center) && secure(c.url) && Date.parse(c.valid_from) < Date.parse(c.valid_to);

/** Shows nothing of an answer that is not whole or contradicts itself. It never makes another one. */
export function usable(data: unknown, asked: Question, isSample: boolean): data is DayAnswer {
  const a = data as DayAnswer | null;
  if (typeof a !== "object" || !a || a.schema !== 1) return false;
  if (a.date !== asked.date || a.sample !== isSample || (isSample && !isText(a.sample_text))) return false;
  if (!CALLS.includes(a.call) || !isText(a.headline) || !isText(a.text)) return false;
  if (![a.conditions, a.warnings, a.facts].every(Array.isArray)) return false;
  if (![...a.conditions, ...a.warnings, ...a.facts].every(hasText)) return false;
  if (!a.facts.every((f) => f.resort && f.tour)) return false;
  const { danger, tour } = a;
  const level = danger?.level ?? null;
  // No credit, no rating. And High is never beside a tour. With no level the list is empty, and a list.
  if (danger && !(Array.isArray(danger.credits) && danger.credits.every(isFull))) return false;
  if (danger && level !== null && (WORDS[level] !== danger.word || !danger.credits.length)) return false;
  if (isHigh(a) && (tour || !["resort", "no_call"].includes(a.call))) return false;
  if (a.call === "backcountry_if") return tour !== null && a.conditions.length > 0;
  if (a.call !== "backcountry") return true;
  // The one answer that is a go needs all of its proof.
  return (
    tour !== null &&
    danger?.state === "ranked" &&
    level !== null &&
    !a.conditions.length &&
    asked.group.gear_and_training === true &&
    !Number.isNaN(Date.parse(a.good_until ?? ""))
  );
}

const isHigh = (a: DayAnswer) =>
  (a.danger?.level ?? 0) >= 4 || a.danger?.state === "high" || a.reason === "high_danger";

/** What is left of an answer whose rating was High, or may have been. */
export interface High {
  /** With its level and credit, from a whole answer. Else null, and then the words name no level. */
  danger: DayDanger | null;
  url: string | null;
  /** The end of the rating. Null when the answer has none. */
  end: number | null;
}
export function highOf(data: unknown, isWhole: boolean): High | null {
  const a = data as DayAnswer | null;
  if (typeof a !== "object" || !a) return null;
  const mayApply = Array.isArray(a.warnings) && a.warnings.some((w) => w?.code === "high_may_apply");
  if (!mayApply && !isHigh(a)) return null;
  const url = a.danger?.official_forecast;
  const danger = isWhole && (a.danger?.level ?? 0) >= 4 ? a.danger : null;
  const last = Math.max(...(danger?.credits ?? []).map((c) => Date.parse(c.valid_to)));
  const end = !danger ? Number.NaN : a.good_until ? Date.parse(a.good_until) : last;
  return { danger, url: secure(url) ? url : null, end: Number.isNaN(end) ? null : end };
}
/** A High is about the closest tour for a day, a start and a kind of tour. Weights, passes and the
 * answer on gear do not change it. With one start its limit does not change which tour is the closest.
 * With more starts it can, so there the limits count. Without the limits it is the key of all Highs
 * that can be about this question too. */
export const highKey = ({ date, kind, starts }: Question, isAnyLimit = starts.length < 2): string =>
  JSON.stringify([date, kind, starts.map(({ limit_min, ...at }) => (isAnyLimit ? at : { ...at, limit_min }))]);

/** One form for a route with no known drive, here and in the list of the backcountry side. */
export function fittingText({ fitting, drive_not_known }: Tour): string {
  const head = fitting === 1 ? "The only route that fits" : "The closest of " + fitting + " routes that fit";
  if (!drive_not_known) return head;
  return head + ". " + drive_not_known + " more with no known drive, so not compared";
}

const BESIDE: Record<string, string> = {
  snow_raises_danger: "new_snow",
  considerable: "avalanche_danger",
  high_may_apply: "avalanche_danger",
};
/** The warnings of one fact. With no such row, or an unknown code, a warning stands in the list for all. */
export const warningsAt = ({ warnings, facts }: DayAnswer, factor: string | null) =>
  warnings.filter((w) => {
    const beside = BESIDE[w.code];
    return (beside && facts.some((f) => f.factor === beside) ? beside : null) === factor;
  });

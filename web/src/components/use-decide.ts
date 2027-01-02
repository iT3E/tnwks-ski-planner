import { useCallback, useEffect, useMemo, useState } from "react";
import { GIVE_UP_MS, READ_AGAIN_MS } from "@/lib/again";
import { type DayAnswer, fromLink, type High, highKey, highOf, type Question, usable } from "@/lib/decide";
import { CLOCK_OFF_MS } from "@/lib/device-clock";

const SAMPLE_PATH = "/api/day-call-sample";
const LOOK_MS = 1000;
const SOON_MS = 60_000;
/** With no end of its own an answer holds this long. The next read comes long before. */
const LONGEST_MS = 30 * 60_000;

/** Goes to an address of this page. Each part of the page that reads the address looks again. */
export function goTo(hash: string, isNew = true) {
  const url = hash || location.pathname + location.search;
  if (isNew) history.pushState(null, "", url);
  else history.replaceState(null, "", url);
  dispatchEvent(new PopStateEvent("popstate"));
}

/** Is the screen open, and with which settings of a link? The back button of a phone closes it. */
export function useDayOpen() {
  const [hash, setHash] = useState(() => location.hash);
  useEffect(() => {
    const change = () => setHash(location.hash);
    addEventListener("popstate", change);
    addEventListener("hashchange", change);
    return () => {
      removeEventListener("popstate", change);
      removeEventListener("hashchange", change);
    };
  }, []);
  return useMemo(() => fromLink(hash), [hash]);
}

interface Came {
  key: string;
  /** Null when the read failed or the answer is not whole. */
  answer: DayAnswer | null;
  /** A person asked again, and the next answer is not here yet. */
  isOld?: boolean;
  /** The time of this device, its counter that no clock change moves, and the time of the server. */
  at: number;
  ran: number;
  server: number;
}
type State = "loading" | "failed" | "clock" | "ended" | "ready";
export interface Look {
  state: State;
  answer: DayAnswer | null;
  /** With no answer to show: the last one for this day, start and kind was High, or may have been.
   * Or only one with other drive limits was. */
  high: (Pick<High, "danger" | "url"> & { isOther: boolean }) | null;
  retry(): void;
}

type Kept = High & Pick<Came, "at" | "ran" | "server">;
/** What is known of the rating for one question. Only a rating that may show replaces a High. */
interface Highs {
  /** The same day, starts and kind, with any drive limits. */
  anyLimit: string;
  /** The last one with its level, until its time is over. */
  named?: Kept;
  /** One that names no level: it may have been High, or the clock was wrong. */
  bare?: Kept;
  /** The last answer, when it had a rating that may show. */
  rated?: Came;
}
/** They stay when the person goes to another screen of the page and comes back. Nothing of it is stored. */
const HIGHS = new Map<string, Highs>();
const since = (c: Pick<Came, "at" | "ran">) => Math.max(Date.now() - c.at, performance.now() - c.ran);
const isClockOff = (c: Pick<Came, "at" | "server">) => !(Math.abs(c.at - c.server) <= CLOCK_OFF_MS);

const isOver = (h: Kept) => h.end !== null && h.server + since(h) >= h.end;

function highNow(key: string, anyLimit: string, state: State): Look["high"] {
  if (state === "ready") return null;
  const own = HIGHS.get(key);
  // The time of the answer is over, or nobody can tell: no level, and the official forecast.
  const isUnsure = state === "ended" || state === "clock";
  if (own?.named && !isUnsure && !isOver(own.named)) return { ...own.named, isOther: false };
  const left = (all: Highs[], isOther: boolean): Look["high"] => {
    const highs = all
      .flatMap(({ bare, named }) => [bare, named])
      .filter((h) => h && (!isOver(h) || (isUnsure && h === own?.named)));
    return highs.length ? { danger: null, url: highs.find((h) => h?.url)?.url ?? null, isOther } : null;
  };
  // This question first, and only with its own link: the one of another tour can be of another center.
  const mine = own && left([own], false);
  if (mine) return mine;
  // A rating for this question is here, so the load of the next one is no reason for a warning.
  if (state === "loading" && own?.rated && stateOf(own.rated, own.rated.key) === "ready") return null;
  // With other limits another tour can be the closest, so a High from there names no level here.
  return left([...HIGHS.values()].filter((h) => h !== own && h.anyLimit === anyLimit), true);
}

/** An answer with no rating, or with one that may not show, does not end a High from before. */
function remember(key: string, anyLimit: string, came: Came, high: High | null) {
  const isRated = (came.answer?.danger?.level ?? null) !== null && stateOf(came, came.key) === "ready";
  const now: Highs = isRated ? { anyLimit, rated: came } : { ...HIGHS.get(key), anyLimit, rated: undefined };
  if (high) now[high.danger && !isClockOff(came) ? "named" : "bare"] = { ...came, ...high };
  if (now.named || now.bare || now.rated) HIGHS.set(key, now);
  else HIGHS.delete(key);
}

function stateOf(came: Came | null, key: string | null): State {
  // The answer to another question never stands here, not even for a moment.
  if (!came || came.key !== key || came.isOld) return "loading";
  if (!came.answer) return "failed";
  // No time of the server proves nothing, so it counts as wrong.
  if (isClockOff(came)) return "clock";
  const end = came.answer.good_until ? Date.parse(came.answer.good_until) - came.server : LONGEST_MS;
  return since(came) < Math.min(end, LONGEST_MS) ? "ready" : "ended";
}

/** Asks the server, again when the question changes, every ten minutes, and when the rating ends. */
export function useDecide(isSample: boolean, question: Question | null): Look {
  const body = question && JSON.stringify(question);
  const [came, setCame] = useState<Came | null>(null);
  const [turn, setTurn] = useState(0);
  const [, setSeen] = useState("");
  const highs = question ? [isSample, highKey(question)].join(" ") : "";
  const anyLimit = question ? [isSample, highKey(question, true)].join(" ") : "";
  useEffect(() => {
    if (!body) return;
    const stop = new AbortController();
    const late = setTimeout(() => stop.abort(), GIVE_UP_MS);
    let isGone = false;
    const end = (answer: DayAnswer | null, server: number, data?: unknown) => {
      if (isGone) return;
      const came = { key: body, answer, at: Date.now(), ran: performance.now(), server };
      remember(highs, anyLimit, came, highOf(data, answer !== null));
      setCame(came);
    };
    const read = async () => {
      const headers = { "Content-Type": "application/json" };
      const path = isSample ? SAMPLE_PATH : "/api/day-call";
      const reply = await fetch(path, { method: "POST", headers, body, signal: stop.signal });
      if (!reply.ok) throw new Error("no answer");
      const data: unknown = await reply.json();
      const isWhole = usable(data, JSON.parse(body) as Question, isSample);
      end(isWhole ? data : null, Date.parse(reply.headers.get("Date") ?? ""), data);
    };
    read()
      .catch(() => end(null, Number.NaN))
      .finally(() => clearTimeout(late));
    return () => {
      isGone = true;
      clearTimeout(late);
      stop.abort();
    };
  }, [body, highs, anyLimit, isSample, turn]);
  useEffect(() => {
    const tried = Date.now();
    const look = () => {
      const state = stateOf(came, body);
      // Draws again when the state changes, and when the time of a High is over.
      const high = highNow(highs, anyLimit, state);
      setSeen([state, high && (high.danger ? "high" : "no level"), high?.isOther].join(" "));
      const wait = state === "ready" ? READ_AGAIN_MS : SOON_MS;
      if (body && !document.hidden && Math.abs(Date.now() - tried) >= wait) setTurn((n) => n + 1);
    };
    const every = setInterval(look, LOOK_MS);
    return () => clearInterval(every);
  }, [came, body, highs, anyLimit, turn]);
  const retry = useCallback(() => {
    setCame((old) => old && { ...old, isOld: true });
    setTurn((n) => n + 1);
  }, []);
  const state = stateOf(came, body);
  const answer = state === "ready" ? (came?.answer ?? null) : null;
  return { state, answer, high: highNow(highs, anyLimit, state), retry };
}

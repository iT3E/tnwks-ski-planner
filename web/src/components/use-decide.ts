import { useCallback, useEffect, useMemo, useState } from "react";
import { GIVE_UP_MS, READ_AGAIN_MS } from "@/lib/again";
import { type DayAnswer, fromLink, highOf, type Question, usable } from "@/lib/decide";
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
  /** The last answer to this question was High, or may have been. A failed read does not end that. */
  high: { url: string | null } | null;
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
  /** With no answer to show: the one before was High, or may have been. */
  high: { url: string | null } | null;
  retry(): void;
}

function stateOf(came: Came | null, key: string | null): State {
  // The answer to another question never stands here, not even for a moment.
  if (!came || came.key !== key || came.isOld) return "loading";
  if (!came.answer) return "failed";
  // No time of the server proves nothing, so it counts as wrong.
  if (!(Math.abs(came.at - came.server) <= CLOCK_OFF_MS)) return "clock";
  const end = came.answer.good_until ? Date.parse(came.answer.good_until) - came.server : LONGEST_MS;
  const since = Math.max(Date.now() - came.at, performance.now() - came.ran);
  return since < Math.min(end, LONGEST_MS) ? "ready" : "ended";
}

/** Asks the server, again when the question changes, every ten minutes, and when the rating ends. */
export function useDecide(isSample: boolean, question: Question | null): Look {
  const body = question && JSON.stringify(question);
  const [came, setCame] = useState<Came | null>(null);
  const [turn, setTurn] = useState(0);
  const [, setSeen] = useState<State>("loading");
  useEffect(() => {
    if (!body) return;
    const stop = new AbortController();
    const late = setTimeout(() => stop.abort(), GIVE_UP_MS);
    let isGone = false;
    const end = (answer: DayAnswer | null, server: number, data?: unknown) => {
      if (isGone) return;
      const came = { key: body, answer, at: Date.now(), ran: performance.now(), server };
      setCame((old) => {
        const before = !answer && old?.key === body ? old.high : null;
        return { ...came, high: highOf(data) ?? before };
      });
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
  }, [body, isSample, turn]);
  useEffect(() => {
    const tried = Date.now();
    const look = () => {
      const state = stateOf(came, body);
      setSeen(state);
      const wait = state === "ready" ? READ_AGAIN_MS : SOON_MS;
      if (body && !document.hidden && Math.abs(Date.now() - tried) >= wait) setTurn((n) => n + 1);
    };
    const every = setInterval(look, LOOK_MS);
    return () => clearInterval(every);
  }, [came, body, turn]);
  const retry = useCallback(() => {
    setCame((old) => old && { ...old, isOld: true });
    setTurn((n) => n + 1);
  }, []);
  const state = stateOf(came, body);
  const answer = state === "ready" ? (came?.answer ?? null) : null;
  return { state, answer, high: !answer && came?.key === body ? came.high : null, retry };
}

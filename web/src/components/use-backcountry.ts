import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { clockIsRight, fairDay, isOver, type Lists, withoutRatings } from "@/lib/backcountry";
import { homeAddress } from "@/lib/home";
import { type Address, type Answer, readAddress, writeAddress } from "@/lib/flow";

const PATH = "/api/backcountry-sample";
const LOOK_MS = 1000;
const AGAIN_MS = 15 * 60_000;
const SOON_MS = 60_000;

/** The server writes this tag into the HTML when the setting is on. */
export const hasSample = () =>
  document.querySelector('meta[name="backcountry-sample"][content="on"]') !== null;

interface Came {
  data: Answer;
  at: number;
}
/** One letter per day: c for a clock that is off, o for a day that ran out, a dot for good. */
function marks(came: Came | null, latest: number): string {
  if (!came) return "";
  const now = Date.now();
  const isRight = clockIsRight(came.data.server_time, came.at, latest, now);
  return came.data.days.map((d) => (!isRight ? "c" : isOver(d, now) ? "o" : ".")).join("");
}

/** Loads the days and looks at them each second, so values vanish on time even offline. */
export function useBackcountry() {
  const [came, setCame] = useState<Came | null>(null);
  const [failed, setFailed] = useState(false);
  const [turn, setTurn] = useState(0);
  const [, setSeen] = useState("");
  const latest = useRef(0);
  const asked = useRef(0);
  useEffect(() => {
    const stop = new AbortController();
    asked.current = Date.now();
    const read = async () => {
      const answer = await fetch(PATH, { signal: stop.signal });
      if (!answer.ok) throw new Error("no answer");
      const data = (await answer.json()) as Answer;
      const at = Date.now();
      latest.current = at;
      setCame({ data, at });
      setFailed(false);
    };
    read().catch(() => stop.signal.aborted || setFailed(true));
    return () => stop.abort();
  }, [turn]);
  useEffect(() => {
    const look = () => {
      const now = Date.now();
      const found = marks(came, latest.current);
      latest.current = Math.max(latest.current, now);
      setSeen(found);
      const wait = /[co]/.test(found) ? SOON_MS : AGAIN_MS;
      if (!document.hidden && Math.abs(now - asked.current) >= wait) setTurn((n) => n + 1);
    };
    const every = setInterval(look, LOOK_MS);
    return () => clearInterval(every);
  }, [came]);
  const now = marks(came, latest.current);
  const days = useMemo<Lists[]>(
    () =>
      came?.data.days.map((d, i) => (now[i] === "." ? fairDay(d) : withoutRatings(d))) ?? [],
    [came, now],
  );
  const retry = useCallback(() => setTurn((n) => n + 1), []);
  return {
    answer: came?.data ?? null,
    days,
    failed: failed && !came,
    wrongClock: now.includes("c"),
    retry,
  };
}

const read = () => readAddress(location.hash);
/** Area, spot and tab are in the address, so that the back button of a phone goes one step back. */
export function useAddress(): [Address | null, (next: Address | null, isSame?: boolean) => void] {
  const [address, setAddress] = useState(read);
  useEffect(() => {
    const change = () => setAddress(read());
    addEventListener("popstate", change);
    addEventListener("hashchange", change);
    return () => {
      removeEventListener("popstate", change);
      removeEventListener("hashchange", change);
    };
  }, []);
  const go = useCallback((next: Address | null, isSame = false) => {
    const url = next ? writeAddress(next) : homeAddress();
    // Another tab of the same spot is no step of its own.
    if (isSame) history.replaceState(null, "", url);
    else history.pushState(null, "", url);
    setAddress(next);
  }, []);
  return [address, go];
}

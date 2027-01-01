import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { cameOver, due, GIVE_UP_MS, type Tries } from "./again.ts";
import { askCall, type Call, readResults, type Results, type Start } from "./api.ts";
import { readStarts, writeStarts } from "./starts.ts";
import { clockFits, highDays, wentBack, withoutRatings } from "./device-clock.ts";
import { summaryEnds } from "./words.ts";

export interface Planner {
  /** With a wrong clock, there is no avalanche rating in it. */
  data: Results | null;
  /** The clock of this device does not fit to the one of the server. */
  wrongClock: boolean;
  /** With a wrong clock: the days whose answer had a rating that is or may be High. */
  hiddenHigh: string[];
  /** The first read failed, and there is nothing to show. */
  failed: boolean;
  /** The last read failed, and the results on the page are from this time. */
  since: number | null;
  day: string | null;
  setDay(day: string): void;
  starts: Start[];
  setStarts(starts: Start[]): void;
  call: Call | null;
  busy: boolean;
  /** The server gave no call for this question. */
  noAnswer: boolean;
  now: number;
  retry(): void;
}

export function usePlanner(): Planner {
  const [came, setCame] = useState<{ results: Results; at: number } | null>(null);
  const [failed, setFailed] = useState(false);
  const [day, setDay] = useState<string | null>(null);
  const [starts, keepStarts] = useState<Start[]>(readStarts);
  const [answer, setAnswer] = useState<{ question: string; call: Call | null } | null>(null);
  const [now, setNow] = useState(Date.now);
  const [turn, setTurn] = useState(0);
  const answers = useRef(new Map<string, Call>());
  const tries = useRef<Tries>({ read: 0, tried: 0, fails: 0, overs: 0, busy: false });
  const ends = useRef<number[]>([]);
  // The latest time of this device since the last answer.
  const latest = useRef(0);
  const [back, setBack] = useState(false);

  const read = useCallback(async (signal?: AbortSignal) => {
    const stop = new AbortController();
    const end = () => stop.abort();
    signal?.addEventListener("abort", end);
    const late = setTimeout(end, GIVE_UP_MS);
    tries.current = { ...tries.current, tried: Date.now(), busy: true };
    try {
      const next = await readResults(stop.signal);
      const at = Date.now();
      ends.current = summaryEnds(next);
      const overs = cameOver(ends.current, at) ? tries.current.overs + 1 : 0;
      tries.current = { ...tries.current, read: at, fails: 0, overs };
      setCame({ results: next, at });
      latest.current = at;
      setBack(false);
      setFailed(false);
      setDay((old) =>
        next.days.some((d) => d.date === old) ? old : (next.days[0]?.date ?? null),
      );
    } catch {
      // The numbers of before stay, and their age is on the page.
      if (!signal?.aborted) {
        tries.current = { ...tries.current, fails: tries.current.fails + 1 };
        setFailed(true);
      }
    } finally {
      clearTimeout(late);
      signal?.removeEventListener("abort", end);
      tries.current = { ...tries.current, busy: false };
    }
    setNow(Date.now());
  }, []);

  useEffect(() => {
    const stop = new AbortController();
    void read(stop.signal);
    return () => stop.abort();
  }, [read, turn]);

  // The page can stay open for days, in sight or on a phone that sleeps. So it looks each
  // second, and when it wakes, if it is time to read again. A timer to the end of a rating
  // would stop while the device sleeps.
  useEffect(() => {
    const look = () => {
      const at = Date.now();
      setBack(wentBack(latest.current, at));
      latest.current = Math.max(latest.current, at);
      if (!document.hidden && due(tries.current, Date.now(), ends.current)) void read();
    };
    const wake = () => {
      setNow(Date.now());
      look();
    };
    const clock = setInterval(() => setNow(Date.now()), 60_000);
    const reads = setInterval(look, 1000);
    document.addEventListener("visibilitychange", wake);
    return () => {
      clearInterval(clock);
      clearInterval(reads);
      document.removeEventListener("visibilitychange", wake);
    };
  }, [read]);

  const wrongClock = came !== null && !clockFits(came.results, came.at, now, back);
  const data = useMemo(
    () => came && (wrongClock && came.at < 0 ? withoutRatings(came.results) : came.results),
    [came, wrongClock],
  );
  const hiddenHigh = useMemo(
    () => (came && wrongClock ? highDays(came.results) : []),
    [came, wrongClock],
  );

  const run = data?.run_at;
  const question =
    run && day && starts.length
      ? JSON.stringify([run, day, starts.map((s) => [s.lat, s.lon, s.limit_min]), turn])
      : null;
  useEffect(() => {
    if (!question || !day) return;
    const known = answers.current.get(question);
    if (known) {
      setAnswer({ question, call: known });
      return;
    }
    const stop = new AbortController();
    askCall(day, starts, stop.signal).then(
      (call) => {
        // An answer with no drives is not worth to keep: the router can come back.
        if (call.reason !== "drives_not_known") answers.current.set(question, call);
        setAnswer({ question, call });
      },
      () => {
        if (!stop.signal.aborted) setAnswer({ question, call: null });
      },
    );
    return () => stop.abort();
    // The question holds the day and the starts.
  }, [question]);

  const current = question !== null && answer?.question === question;
  return {
    data,
    wrongClock,
    hiddenHigh,
    failed: failed && !data,
    since: failed && data ? tries.current.read : null,
    day,
    setDay,
    starts,
    setStarts: useCallback((next: Start[]) => {
      writeStarts(next);
      keepStarts(next);
    }, []),
    // The answer of before stays on the page, a bit pale, until the new one is
    // there. An answer for another day would be wrong, so that one goes away.
    call: question && answer?.call && (current || answer.call.date === day) ? answer.call : null,
    busy: question !== null && !current,
    noAnswer: current && answer?.call === null,
    now,
    retry: useCallback(() => setTurn((t) => t + 1), []),
  };
}
